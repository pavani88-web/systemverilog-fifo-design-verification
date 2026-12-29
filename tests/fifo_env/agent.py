"""Driver and monitor: the only two classes that touch DUT pins.

Race-free timing for a 10 ns clock (rising edges at t):
    t          DUT samples its inputs
    t + 1 ns   driver changes the inputs (models clock-to-output + hold)
    t + 5 ns   falling edge: monitor samples settled inputs and outputs
Inputs therefore never change on the edge that samples them, and the monitor
never reads a signal that is still updating.
"""

from cocotb.triggers import FallingEdge, ReadOnly, RisingEdge, Timer

from .transaction import CycleSample, Outputs, Request

CLOCK_NS = 10


def _int(handle):
    v = handle.value
    return int(v) if v.is_resolvable else None


def read_outputs(dut) -> Outputs:
    return Outputs(
        rd_data=_int(dut.rd_data), rd_valid=_int(dut.rd_valid), full=_int(dut.full),
        empty=_int(dut.empty), occupancy=_int(dut.occupancy),
        overflow=_int(dut.overflow), underflow=_int(dut.underflow),
    )


class FifoDriver:
    def __init__(self, dut):
        self.dut = dut

    def idle(self, rst_n=0):
        self._apply(Request(rst_n=rst_n))

    def _apply(self, r: Request):
        self.dut.rst_n.value = r.rst_n
        self.dut.wr_en.value = r.wr_en
        self.dut.rd_en.value = r.rd_en
        self.dut.wr_data.value = r.wr_data

    async def drive(self, r: Request) -> None:
        """Hold `r` across exactly one rising edge; returns 1 ns after it."""
        self._apply(r)
        await RisingEdge(self.dut.clk)
        await Timer(1, "ns")


class FifoMonitor:
    """Passive: samples pins (never the driver's intent) and broadcasts."""

    def __init__(self, dut):
        self.dut = dut
        self.subscribers = []
        self.cycle = 0

    async def run(self):
        d = self.dut
        # The clock starts low, so no falling edge precedes the first rising edge.
        # Sample that first cycle by time, or its request would go unseen.
        await Timer(CLOCK_NS // 2 - 1, "ns")
        while True:
            await ReadOnly()
            s = CycleSample(
                cycle=self.cycle,
                req=Request(int(d.wr_en.value), int(d.rd_en.value),
                            int(d.wr_data.value), int(d.rst_n.value)),
                out=read_outputs(d),
            )
            for sub in self.subscribers:
                sub.write(s)
            self.cycle += 1
            await FallingEdge(d.clk)
