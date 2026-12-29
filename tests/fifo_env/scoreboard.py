"""Scoreboard: two independent checkers fed by the same monitor stream.

1. Cycle checker   - every output, every cycle, against the reference model.
2. Transaction log - rebuilds the data stream from the DUT's own interface
   (what it claimed to accept, what it returned) and explains data errors as
   dropped, duplicated, reordered or corrupted entries.

No cocotb dependency, so its ability to fail is itself unit-tested.
"""

from collections import deque
from dataclasses import dataclass, fields

from .reference_model import FifoReferenceModel
from .transaction import CycleSample, Outputs, Request

MAX_LOGGED = 15


@dataclass(frozen=True)
class Mismatch:
    cycle: int
    check: str
    expected: object
    actual: object
    detail: str = ""


class FifoScoreboard:
    def __init__(self, data_width: int, depth: int, seed=None, log=print):
        self.model = FifoReferenceModel(data_width, depth)
        self.depth = depth
        self.seed = seed
        self.log = log
        self.mismatches: list[Mismatch] = []
        self.error_count = 0
        self.cycles_checked = 0
        self.accepted_writes = 0
        self.accepted_reads = 0
        self.rejected_writes = 0
        self.rejected_reads = 0
        self._expected: Outputs | None = None  # None until the first reset edge
        self._inflight: deque[int] = deque()   # accepted by the DUT, not yet read
        self._history: deque[int] = deque(maxlen=max(4, 2 * depth))
        self._prev_req: Request | None = None
        self._read_due = False

    def _fail(self, cycle, check, expected, actual, detail=""):
        self.error_count += 1
        if len(self.mismatches) < 200:
            self.mismatches.append(Mismatch(cycle, check, expected, actual, detail))
        if self.error_count <= MAX_LOGGED:
            self.log(
                f"[SCOREBOARD-FAIL] cycle={cycle} check={check} expected={expected} "
                f"actual={actual} seed={self.seed} {detail}".rstrip()
            )

    def write(self, s: CycleSample) -> None:
        """Analysis-port style entry point, called once per cycle by the monitor."""
        if self._expected is not None:
            self.cycles_checked += 1
            for f in fields(Outputs):
                exp, act = getattr(self._expected, f.name), getattr(s.out, f.name)
                if exp != act:
                    self._fail(s.cycle, f.name, exp, act)
            self._check_stream(s)
        if self._expected is not None or not s.req.rst_n:
            self._expected = self.model.clock_edge(s.req)
        self._note_request(s)

    # -- transaction-level view --------------------------------------------------
    def _check_stream(self, s: CycleSample) -> None:
        o = s.out
        if o.rd_valid and not self._read_due:
            self._fail(s.cycle, "unauthorized_read", "no read data", o.rd_data)
        if self._read_due and not o.rd_valid:
            self._fail(s.cycle, "missing_read", "rd_valid=1", o.rd_valid)
        if o.rd_valid and self._read_due:
            if not self._inflight:
                self._fail(s.cycle, "unauthorized_read", "nothing stored", o.rd_data)
            else:
                want = self._inflight.popleft()
                if o.rd_data != want:
                    self._fail(s.cycle, "stream_order", want, o.rd_data, self._diagnose(o.rd_data))
                self._history.append(want)
        if o.occupancy is not None and o.occupancy != len(self._inflight):
            self._fail(s.cycle, "conservation", len(self._inflight), o.occupancy,
                       "accepted writes - accepted reads != occupancy")

    def _diagnose(self, got) -> str:
        if got in self._inflight:
            return "diagnosis=dropped_or_reordered (value belongs to a later entry)"
        if got in self._history:
            return "diagnosis=duplicated (value was already read)"
        return "diagnosis=corrupted (value is not in flight)"

    def _note_request(self, s: CycleSample) -> None:
        """Record what the DUT's flags say the coming edge will accept."""
        self._read_due = False
        if not s.req.rst_n:
            self._inflight.clear()
            self._history.clear()
            return
        if self._expected is None:
            return
        if s.req.wr_en:
            if s.out.full:
                self.rejected_writes += 1
            else:
                self.accepted_writes += 1
                self._inflight.append(s.req.wr_data)
        if s.req.rd_en:
            if s.out.empty:
                self.rejected_reads += 1
            else:
                self.accepted_reads += 1
                self._read_due = True

    def check(self) -> None:
        """End-of-test verdict."""
        if self.cycles_checked == 0:
            raise AssertionError("scoreboard checked zero cycles")
        if self.error_count:
            first = self.mismatches[0]
            raise AssertionError(
                f"scoreboard: {self.error_count} mismatches, first at cycle {first.cycle}: "
                f"{first.check} expected={first.expected} actual={first.actual} seed={self.seed}"
            )
