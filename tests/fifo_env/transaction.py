"""Transaction objects passed between the environment's components."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Request:
    """What the driver applies for one clock cycle (UVM: sequence item)."""

    wr_en: int = 0
    rd_en: int = 0
    wr_data: int = 0
    rst_n: int = 1


@dataclass(frozen=True)
class Outputs:
    """The registered/flag outputs visible between two clock edges.

    A field is None when the simulator reports X or Z on that signal.
    """

    rd_data: int | None
    rd_valid: int | None
    full: int | None
    empty: int | None
    occupancy: int | None
    overflow: int | None
    underflow: int | None


@dataclass(frozen=True)
class CycleSample:
    """Everything the monitor saw in one cycle.

    `req` is what the NEXT rising edge will sample; `out` is the result of the
    PREVIOUS rising edge.
    """

    cycle: int
    req: Request
    out: Outputs
