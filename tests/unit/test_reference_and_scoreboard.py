"""Tests of the testbench itself: plain pytest, no simulator needed.

A checker that can never fail is worthless, so these prove that the model obeys
the specification table and that the scoreboard flags each class of error.
"""

import sys
from dataclasses import replace
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fifo_env.functional_coverage import FifoCoverage
from fifo_env.reference_model import FifoReferenceModel
from fifo_env.scoreboard import FifoScoreboard
from fifo_env.transaction import CycleSample, Request

RESET = Request(rst_n=0)


def w(d):
    return Request(wr_en=1, wr_data=d)


R = Request(rd_en=1)


def test_model_orders_data_and_has_one_cycle_latency():
    m = FifoReferenceModel(8, 4)
    m.clock_edge(RESET)
    m.clock_edge(w(0xA1))
    m.clock_edge(w(0xB2))
    assert m.outputs().rd_valid == 0
    assert (m.clock_edge(R).rd_data, m.outputs().rd_valid) == (0xA1, 1)
    assert m.clock_edge(R).rd_data == 0xB2
    held = m.clock_edge(Request())
    assert (held.rd_data, held.rd_valid) == (0xB2, 0)


def test_model_simultaneous_policy_at_boundaries():
    m = FifoReferenceModel(8, 2)
    m.clock_edge(RESET)
    both = Request(wr_en=1, rd_en=1, wr_data=7)
    o = m.clock_edge(both)  # empty: write accepted, read rejected
    assert (o.occupancy, o.underflow, o.rd_valid) == (1, 1, 0)
    o = m.clock_edge(both)  # middle: both accepted
    assert (o.occupancy, o.rd_valid, o.overflow, o.underflow) == (1, 1, 0, 0)
    m.clock_edge(w(8))
    o = m.clock_edge(both)  # full: read accepted, write rejected
    assert (o.occupancy, o.overflow, o.rd_valid) == (1, 1, 1)


def test_model_masks_data_to_width():
    m = FifoReferenceModel(4, 1)
    m.clock_edge(w(0xFF))
    assert m.clock_edge(R).rd_data == 0xF


def play(corrupt=None, depth=4):
    """Run a perfect 'DUT' (a second model) through the scoreboard, optionally
    corrupting its outputs with corrupt(cycle, outputs)."""
    dut, sb = FifoReferenceModel(8, depth), FifoScoreboard(8, depth, log=lambda *_: None)
    reqs = [RESET, RESET, w(10), w(11), w(12), w(13), w(14), R, R, R, R, R, Request(), Request()]
    out = dut.outputs()
    for c, req in enumerate(reqs):
        seen = corrupt(c, out) if corrupt else out
        sb.write(CycleSample(c, req, seen))
        out = dut.clock_edge(req)
    return sb


def test_scoreboard_accepts_a_correct_stream():
    sb = play()
    sb.check()
    assert (sb.accepted_writes, sb.rejected_writes) == (4, 1)
    assert (sb.accepted_reads, sb.rejected_reads) == (4, 1)


@pytest.mark.parametrize(
    "field,value",
    [("rd_data", 99), ("rd_data", None), ("rd_valid", 0), ("full", 1), ("empty", 1),
     ("occupancy", 0), ("overflow", 1), ("underflow", 1)],
)
def test_scoreboard_flags_each_wrong_output(field, value):
    # cycle 9 is mid-drain: rd_valid=1, occupancy=2, no flags set
    sb = play(lambda c, o: replace(o, **{field: value}) if c == 9 else o)
    assert any(m.check == field and m.cycle == 9 for m in sb.mismatches)
    with pytest.raises(AssertionError):
        sb.check()


@pytest.mark.parametrize(
    "value,word", [(12, "dropped"), (10, "duplicated"), (77, "corrupted")]
)
def test_scoreboard_classifies_data_errors(value, word):
    sb = play(lambda c, o: replace(o, rd_data=value) if c == 9 else o)
    assert any(m.check == "stream_order" and word in m.detail for m in sb.mismatches)


def test_scoreboard_rejects_an_empty_run():
    with pytest.raises(AssertionError, match="zero cycles"):
        FifoScoreboard(8, 4).check()


def test_coverage_flags_illegal_state():
    cov = FifoCoverage(8, 4)
    m = FifoReferenceModel(8, 4)
    m.clock_edge(RESET)
    cov.write(CycleSample(0, RESET, m.outputs()))
    cov.write(CycleSample(1, Request(), replace(m.outputs(), full=1)))
    assert cov.illegal["full_and_empty"] == 1


def test_coverage_exclusions_match_depth():
    names = lambda d: {n for n in FifoCoverage(8, d).bins}
    assert "occ_state.mid" in names(16)
    assert "occ_state.mid" not in names(1)
    assert "occ_state.one" not in names(1)
