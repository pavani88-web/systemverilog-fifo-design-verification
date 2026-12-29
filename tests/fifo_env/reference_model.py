"""Golden reference model.

Written from docs/design_specification.md, not from the RTL. It stores data in a
Python deque and has no pointers, no address arithmetic and no occupancy
counter, so a pointer or counter bug in the RTL cannot be mirrored here.
It has no cocotb dependency and is unit-tested on its own (tests/unit).
"""

from collections import deque

from .transaction import Outputs, Request


class FifoReferenceModel:
    def __init__(self, data_width: int, depth: int):
        if data_width < 1 or depth < 1:
            raise ValueError("data_width and depth must be >= 1")
        self.data_width = data_width
        self.depth = depth
        self.fifo: deque[int] = deque()
        self.rd_data = 0
        self.rd_valid = 0
        self.overflow = 0
        self.underflow = 0

    def outputs(self) -> Outputs:
        return Outputs(
            rd_data=self.rd_data,
            rd_valid=self.rd_valid,
            full=int(len(self.fifo) == self.depth),
            empty=int(not self.fifo),
            occupancy=len(self.fifo),
            overflow=self.overflow,
            underflow=self.underflow,
        )

    def clock_edge(self, req: Request) -> Outputs:
        """Advance one rising clock edge and return the outputs that follow it."""
        if not req.rst_n:
            self.fifo.clear()
            self.rd_data = self.rd_valid = self.overflow = self.underflow = 0
            return self.outputs()

        # REQ-030: both decisions use the state before the edge.
        can_write = len(self.fifo) < self.depth
        can_read = len(self.fifo) > 0
        self.rd_valid = int(bool(req.rd_en) and can_read)
        self.underflow = int(bool(req.rd_en) and not can_read)
        self.overflow = int(bool(req.wr_en) and not can_write)
        if self.rd_valid:
            self.rd_data = self.fifo.popleft()
        if req.wr_en and can_write:
            self.fifo.append(req.wr_data & ((1 << self.data_width) - 1))
        return self.outputs()
