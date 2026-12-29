"""Environment: builds and connects the components, owns start-up and verdict."""

import os
import random
from pathlib import Path

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import Timer

from .agent import CLOCK_NS, FifoDriver, FifoMonitor, read_outputs
from .functional_coverage import FifoCoverage
from .scoreboard import FifoScoreboard
from .transaction import Outputs, Request

DATA_WIDTH = int(os.environ.get("FIFO_DATA_WIDTH", "8"))
DEPTH = int(os.environ.get("FIFO_DEPTH", "16"))
MASK = (1 << DATA_WIDTH) - 1


class FifoEnv:
    def __init__(self, dut, name: str):
        self.dut, self.name = dut, name
        self.seed = int(os.environ.get("COCOTB_RANDOM_SEED", cocotb.RANDOM_SEED))
        # A private generator: the same (seed, test name) always replays the
        # same stimulus no matter which other tests run.
        self.rng = random.Random(f"{self.seed}:{name}")
        self.log = dut._log
        self.driver = FifoDriver(dut)
        self.monitor = FifoMonitor(dut)
        self.scoreboard = FifoScoreboard(DATA_WIDTH, DEPTH, self.seed, dut._log.error)
        self.coverage = FifoCoverage(DATA_WIDTH, DEPTH)
        self.monitor.subscribers += [self.scoreboard, self.coverage]

    @classmethod
    async def start(cls, dut, name: str, reset=True) -> "FifoEnv":
        env = cls(dut, name)
        assert len(dut.wr_data) == DATA_WIDTH, "build and test disagree on DATA_WIDTH"
        assert len(dut.occupancy) == DEPTH.bit_length(), "build and test disagree on DEPTH"
        env.sva_start = env._sva_count()
        env.driver.idle(rst_n=0)
        Clock(dut.clk, CLOCK_NS, "ns").start(start_high=False)
        env._mon = cocotb.start_soon(env.monitor.run())
        await Timer(1, "ns")
        if reset:
            await env.reset()
        return env

    # -- stimulus helpers --------------------------------------------------------
    async def cycle(self, w=0, r=0, d=0, rst_n=1) -> Outputs:
        """Apply one request for one edge and return the outputs after that edge."""
        await self.driver.drive(Request(w, r, d & MASK, rst_n))
        return read_outputs(self.dut)

    async def reset(self, cycles=2, **req):
        for _ in range(cycles):
            out = await self.cycle(rst_n=0, **req)
        return out

    async def push(self, *data):
        for d in data:
            out = await self.cycle(w=1, d=d)
        return out

    async def pop(self, n=1):
        got = []
        for _ in range(n):
            out = await self.cycle(r=1)
            got.append(out.rd_data)
        return got

    def data(self):
        return self.rng.getrandbits(DATA_WIDTH)

    def pattern(self, n):
        """n values that differ from their neighbours as far as the width allows."""
        return [(i * 37 + 1) & MASK for i in range(n)]

    # -- verdict -------------------------------------------------------------------
    def _sva_count(self):
        try:
            return int(self.dut.u_sva.sva_fail_count.value)
        except AttributeError:
            return None         # simulator without concurrent SVA support

    async def finish(self):
        """Flush, then collect the verdict of every checker."""
        await self.cycle()
        await self.cycle()
        self._mon.cancel()
        sb = self.scoreboard
        sva = self._sva_count()
        sva_fails = None if sva is None else sva - self.sva_start
        out = os.environ.get("FIFO_COVERAGE_DIR")
        if out:
            self.coverage.save(Path(out) / f"{self.name}.json", test=self.name, seed=self.seed,
                               cycles=sb.cycles_checked, writes=sb.accepted_writes,
                               reads=sb.accepted_reads)
        self.log.info(
            f"[SUMMARY] test={self.name} seed={self.seed} cycles={sb.cycles_checked} "
            f"writes={sb.accepted_writes} reads={sb.accepted_reads} "
            f"overflows={sb.rejected_writes} underflows={sb.rejected_reads} "
            f"scoreboard_errors={sb.error_count} sva_failures={sva_fails}")
        assert not sva_fails, f"{sva_fails} SVA failures (see [SVA-FAIL] lines)"
        sb.check()
        self.coverage.check()
