"""Transparent functional coverage: named bins with plain hit counters.

Every reachable bin is created with a zero count, so an unhit bin is visible.
Bins that a given DEPTH/DATA_WIDTH cannot reach are listed in `excluded` with
the reason instead of being silently absent. Sampling happens once per clock
cycle from monitor data only; nothing here can mark a bin as hit by itself.
"""

import json
from pathlib import Path

from .transaction import CycleSample

TXN = {(0, 0): "idle", (1, 0): "write", (0, 1): "read", (1, 1): "both"}
ALL_STATES = ("empty", "one", "mid", "almost_full", "full")


class FifoCoverage:
    def __init__(self, data_width: int, depth: int):
        self.w, self.d = data_width, depth
        self.states = [s for s in ALL_STATES if s in {self.state(o) for o in range(depth + 1)}]
        self.bins: dict[str, int] = {}
        self.excluded: dict[str, str] = {}
        self.illegal = {"full_and_empty": 0, "occupancy_above_depth": 0,
                        "both_pointers_wrap_on_one_edge": 0}
        self._declare()
        self._have_reset = False
        self._prev: CycleSample | None = None
        self._writes = self._reads = 0            # accepted since reset
        self._wr_run = self._rd_run = 0
        self._last_data: int | None = None

    def state(self, occ: int) -> str:
        if occ == 0:
            return "empty"
        if occ == self.d:
            return "full"
        if occ == 1:
            return "one"
        if occ == self.d - 1:
            return "almost_full"
        return "mid"

    # -- bin declaration -----------------------------------------------------------
    def _bin(self, name, reachable=True, why=""):
        if reachable:
            self.bins[name] = 0
        else:
            self.excluded[name] = why

    def _declare(self):
        d = self.d
        for s in ALL_STATES:
            ok = s in self.states
            why = f"occupancy class '{s}' does not exist (or equals another class) at DEPTH={d}"
            self._bin(f"occ_state.{s}", ok, why)
            for t in TXN.values():
                self._bin(f"state_x_txn.{s}.{t}", ok, why)
                self._bin(f"reset_x_state.{s}.{t}", ok, why)
        for t in TXN.values():
            self._bin(f"txn.{t}")
        one_deep = "DEPTH=1 is always empty or full, so two accepts never share an edge"
        for b in ("empty_to_nonempty", "nonempty_to_empty", "notfull_to_full",
                  "full_to_notfull", "increment", "decrement"):
            self._bin(f"occ_transition.{b}")
        self._bin("occ_transition.hold_with_both_accepted", d > 1, one_deep)
        for b in ("full.write.rejected", "full.read.accepted", "full.both.read_only_accepted",
                  "empty.read.rejected", "empty.write.accepted", "empty.both.write_only_accepted"):
            self._bin(f"boundary_x_accept.{b}")
        self._bin("boundary_x_accept.last_free_slot.write.accepted")
        self._bin("boundary_x_accept.last_entry.read.accepted")
        for b in ("overflow", "underflow", "overflow_back_to_back", "underflow_back_to_back"):
            self._bin(f"error.{b}")
        for b in ("write_once", "read_once", "write_repeated", "read_repeated"):
            self._bin(f"wrap.{b}")
        for side in ("write", "read"):
            self._bin(f"burst.{side}.single")
            why = "DEPTH=1 cannot accept two in a row on one side"
            self._bin(f"burst.{side}.multiple", d > 1, why)
            self._bin(f"burst.{side}.at_least_depth", d > 1, why)
        for b in ("all_zeros", "all_ones", "same_as_previous"):
            self._bin(f"data.{b}")
        for b in ("alternating_01", "alternating_10"):
            self._bin(f"data.{b}", self.w > 1, "needs DATA_WIDTH >= 2")
        self._bin("data.other", self.w > 2, "DATA_WIDTH <= 2 has no other values")

    def hit(self, name):
        self.bins[name] += 1      # KeyError = reached a bin declared unreachable

    # -- sampling --------------------------------------------------------------------
    def write(self, s: CycleSample) -> None:
        if not self._have_reset:
            self._have_reset = not s.req.rst_n
            return
        o, q = s.out, s.req
        if None in (o.occupancy, o.full, o.empty):
            return                # the scoreboard reports the X
        if o.full and o.empty:
            self.illegal["full_and_empty"] += 1
        if o.occupancy > self.d:
            self.illegal["occupancy_above_depth"] += 1
            return
        st, txn = self.state(o.occupancy), TXN[(q.wr_en, q.rd_en)]
        if not q.rst_n:
            if self._prev is not None and self._prev.req.rst_n:
                self.hit(f"reset_x_state.{st}.{txn}")
            self._end_bursts()
            self._writes = self._reads = 0
            self._prev = s
            return

        self.hit(f"occ_state.{st}")
        self.hit(f"txn.{txn}")
        self.hit(f"state_x_txn.{st}.{txn}")
        wr_ok, rd_ok = q.wr_en and not o.full, q.rd_en and not o.empty
        self._transitions(o, wr_ok, rd_ok)
        self._boundaries(o, q, wr_ok, rd_ok)
        self._wraps(wr_ok, rd_ok)
        self._bursts(wr_ok, rd_ok)
        if wr_ok:
            self._data(q.wr_data)
        self._prev = s

    def _transitions(self, o, wr_ok, rd_ok):
        t = "occ_transition."
        if wr_ok and rd_ok:
            self.hit(t + "hold_with_both_accepted")
        elif wr_ok:
            self.hit(t + "increment")
            if o.occupancy == 0:
                self.hit(t + "empty_to_nonempty")
            if o.occupancy == self.d - 1:
                self.hit(t + "notfull_to_full")
        elif rd_ok:
            self.hit(t + "decrement")
            if o.occupancy == 1:
                self.hit(t + "nonempty_to_empty")
            if o.occupancy == self.d:
                self.hit(t + "full_to_notfull")

    def _boundaries(self, o, q, wr_ok, rd_ok):
        b = "boundary_x_accept."
        if o.full:
            if q.wr_en:
                self.hit(b + "full.write.rejected")
                self.hit("error.overflow")
                if self._prev and self._prev.req.wr_en and self._prev.out.full and self._prev.req.rst_n:
                    self.hit("error.overflow_back_to_back")
            if rd_ok:
                self.hit(b + "full.read.accepted")
            if q.wr_en and rd_ok:
                self.hit(b + "full.both.read_only_accepted")
        if o.empty:
            if q.rd_en:
                self.hit(b + "empty.read.rejected")
                self.hit("error.underflow")
                if self._prev and self._prev.req.rd_en and self._prev.out.empty and self._prev.req.rst_n:
                    self.hit("error.underflow_back_to_back")
            if wr_ok:
                self.hit(b + "empty.write.accepted")
            if q.rd_en and wr_ok:
                self.hit(b + "empty.both.write_only_accepted")
        if wr_ok and o.occupancy == self.d - 1:
            self.hit(b + "last_free_slot.write.accepted")
        if rd_ok and o.occupancy == 1:
            self.hit(b + "last_entry.read.accepted")

    def _wraps(self, wr_ok, rd_ok):
        """Wraps are inferred from accepted counts, not from RTL pointers."""
        wrapped = []
        if wr_ok:
            self._writes += 1
            if self._writes % self.d == 0:
                wrapped.append("write")
                self.hit("wrap.write_once" if self._writes == self.d else "wrap.write_repeated")
        if rd_ok:
            self._reads += 1
            if self._reads % self.d == 0:
                wrapped.append("read")
                self.hit("wrap.read_once" if self._reads == self.d else "wrap.read_repeated")
        if len(wrapped) == 2:
            self.illegal["both_pointers_wrap_on_one_edge"] += 1

    def _close_burst(self, side, n):
        if n == 0:
            return
        if n == 1:
            self.hit(f"burst.{side}.single")
        else:
            self.hit(f"burst.{side}.multiple")
            if n >= self.d:
                self.hit(f"burst.{side}.at_least_depth")

    def _bursts(self, wr_ok, rd_ok):
        if wr_ok:
            self._wr_run += 1
        else:
            self._close_burst("write", self._wr_run)
            self._wr_run = 0
        if rd_ok:
            self._rd_run += 1
        else:
            self._close_burst("read", self._rd_run)
            self._rd_run = 0

    def _end_bursts(self):
        self._bursts(False, False)

    def _data(self, v):
        ones = (1 << self.w) - 1
        alt01 = int("01" * self.w, 2) & ones
        if v == 0:
            self.hit("data.all_zeros")
        elif v == ones:
            self.hit("data.all_ones")
        elif v == alt01:
            self.hit("data.alternating_01")
        elif v == ones ^ alt01:
            self.hit("data.alternating_10")
        else:
            self.hit("data.other")
        if v == self._last_data:
            self.hit("data.same_as_previous")
        self._last_data = v

    # -- results -----------------------------------------------------------------------
    def check(self):
        bad = {k: v for k, v in self.illegal.items() if v}
        if bad:
            raise AssertionError(f"illegal coverage bins hit: {bad}")

    def save(self, path: Path, **meta):
        self._end_bursts()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(
            dict(meta, data_width=self.w, depth=self.d, bins=self.bins,
                 excluded=self.excluded, illegal=self.illegal), indent=1))
