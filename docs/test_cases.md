# Test cases

Every directed test runs under the scoreboard, the assertions and the coverage collector, in addition to its own explicit checks. All 35 run in all ten configurations unless a condition is listed. Run counts are in `reports/regression.csv`; this page describes intent, not results.

## Directed tests, `tests/test_fifo.py`

| ID | Scenario | Expected result |
|---|---|---|
| TC_001 | Initial reset | Reset state after a single edge |
| TC_002 | Reset held 8 cycles with both requests high | Reset state every cycle, no error pulses |
| TC_003 | Single write | Occupancy 1, `rd_data` unchanged |
| TC_004 | Single read | Data returned, `rd_valid` 1, empty again |
| TC_005 | Consecutive writes | Occupancy counts 1 to `DEPTH` |
| TC_006 | Consecutive reads | Occupancy counts down to 0, `rd_valid` each cycle |
| TC_007 | Ordering, random data, four rounds | Read order equals write order |
| TC_008 | Fill to capacity | `full` 1, no overflow |
| TC_009 | Drain to empty | All data returned, `empty` 1, no underflow |
| TC_010 | Full flag timing | `full` only at exactly `DEPTH` |
| TC_011 | Empty flag timing | `empty` only at exactly 0 |
| TC_012 | Three overflow attempts | `overflow` each time, clears after, contents intact |
| TC_013 | Three underflow attempts | `underflow` each time, `rd_data` held, next read correct |
| TC_014 | Read and write together, partly full (`DEPTH` > 1) | Level constant, data streams through |
| TC_015 | Both when full | Read accepted, write rejected |
| TC_016 | Both when empty | Write accepted, read rejected, no bypass |
| TC_017 | Read pointer wrap | Data correct across the wrap |
| TC_018 | Write pointer wrap | FIFO refills to full across the wrap |
| TC_019 | Many wraps with shifting position | Data correct for `2*DEPTH + 2` rounds |
| TC_020 | Reset during each request type at several levels | Reset state, next data is the new data |
| TC_021 | Reset while full | Can be filled and drained again |
| TC_022 | Reset while partly full (`DEPTH` > 1) | Old entries gone |
| TC_023 | Fill and drain with no idle cycles | Data correct |
| TC_024 | Minimum data value | 0 returned after a nonzero value |
| TC_025 | Maximum data value | All ones returned |
| TC_026 | Alternating bit patterns | Both patterns correct in every location |
| TC_027 | Repeated identical values | Correct count and values |
| TC_028 | Idle cycles with `wr_data` toggling | No output changes |
| TC_029 | 4,000 random cycles | No mismatch |
| TC_030 | Walking one and walking zero | Every data bit works |
| TC_031 | Count accepted writes | Exactly `DEPTH` |
| TC_032 | Wrap at every burst offset (non-power-of-two depth) | Data correct |
| TC_033 | Minimum depth (`DEPTH` = 1) | Alternates full and empty |
| TC_034 | Read latency | Old data just before the edge, new data just after |
| TC_035 | Many rejected requests | Contents and order unaffected |

## Randomized tests, `tests/test_fifo_random.py`

`RND_01` to `RND_06`; shapes and aims are in the [verification plan](verification_plan.md#8-random-stimulus).

## SystemVerilog benches

| Bench | Contents |
|---|---|
| `tb_fifo.sv` | Nine directed phases, then 5,000 random cycles. Icarus and Verilator |
| `tb_fifo_crv.sv` | 400 constrained-random transactions of 1 to `DEPTH + 2` cycles. Verilator, `DEPTH` 2 or more |

## Unit tests of the checkers, `tests/unit/`

These corrupt one signal of a perfect stream and require the scoreboard to notice. They are counted separately and are not part of the regression total.
