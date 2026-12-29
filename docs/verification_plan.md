# Verification plan

## 1. Objective

Show, with evidence that can be regenerated, that `sync_fifo` meets every requirement in the [design specification](design_specification.md), and show that the environment would notice if it did not.

## 2. Methods

| Method | Question it answers | Where |
|---|---|---|
| Directed tests | Does each named scenario behave as specified? | `tests/test_fifo.py` |
| Random tests (Python) | Does it survive sequences nobody thought of? | `tests/test_fifo_random.py` |
| Constrained-random (SystemVerilog) | Same, using real `rand` and `constraint` code | `tb/tb_fifo_crv.sv` |
| Portable bench on two simulators | Is a result an artifact of one simulator? | `tb/tb_fifo.sv` |
| Assertions | Is any rule broken on any cycle, and which one? | `tb/fifo_assertions.sv` |
| Formal proof | Can any input sequence break the rules? | `formal/` |
| Functional coverage | Which planned scenarios actually happened? | `tests/fifo_env/functional_coverage.py` |
| Code coverage | Which RTL was never exercised? | Verilator |
| Fault injection | Would we notice a bug? | `mutations/` |
| Unit tests of the checkers | Can the scoreboard fail at all? | `tests/unit/` |

## 3. Simulators

**Verilator is primary.** It runs concurrent SVA, covergroups, constrained randomization and coverage. It is two-state, so it cannot show unknown (X) values. **Icarus Verilog is secondary.** It is four-state, so the portable bench there also proves that no X remains after reset. It does not run concurrent assertions; the checks in `tb_fifo.sv` are immediate checks and are described that way.

## 4. Independence of the reference model

The model is a Python `deque`. It has no pointers, no address arithmetic and no separate counter, and it was written from the specification table. A second check inside the scoreboard rebuilds the data stream from the DUT's own flags and explains an error as dropped or reordered, duplicated, or corrupted.

## 5. Timing discipline

Inputs change 1 ns after the rising edge. The monitor samples on the falling edge, when everything is settled. Nothing is driven or sampled at the active edge, so results do not depend on simulator event ordering.

## 6. Assertions

27 concurrent assertions are bound into the DUT. Each has a matching cover property on its trigger, so a report can show it was exercised rather than vacuously true.

| Group | Assertions |
|---|---|
| Invariants | `OCC_RANGE` `EMPTY_DEF` `FULL_DEF` `NOT_BOTH` `WPTR_RANGE` `RPTR_RANGE` `PTR_OCC` |
| Occupancy | `OCC_INC` `OCC_DEC` `OCC_HOLD_RW` |
| Pointers | `WPTR_ADV` `WPTR_WRAP` `WPTR_HOLD` `RPTR_ADV` `RPTR_WRAP` `RPTR_HOLD` |
| Data | `MEM_WRITE` `WR_REJ_DATA` `RD_LATENCY` `RD_NO_VALID` `RD_HOLD` |
| Error pulses | `OVF_SET` `OVF_CLR` `UNF_SET` `UNF_CLR` |
| Other | `IDLE_STABLE` `RESET` |

`|=>` means "on the next clock edge", and assertions sample just before the edge, so `trigger |=> result` describes registered behaviour directly. All but the invariants and `RESET` are disabled while reset is low. Occupancy is unsigned, so "below zero" would wrap to a large number and is caught by `OCC_RANGE`.

## 7. Functional coverage

Bins are sampled once per cycle from monitor data. Groups: occupancy class, request type, their cross, occupancy transitions, boundary crossed with accept or reject, reset crossed with occupancy and request, error pulses (single and back to back), pointer wraps (first and repeated), burst lengths, and data patterns. Occupancy classes are empty, one, mid, almost full and full.

**Illegal bins** fail the test: full and empty together, occupancy above `DEPTH`, and both pointers wrapping on one edge. The last cannot happen because both pointers would have to be at `DEPTH - 1`, which means full or empty, where only one side is accepted.

**Excluded bins** are listed in the output with a reason. They exist only at small sizes. For example, `DEPTH = 1` has no middle level and can never accept both requests at once.

## 8. Random stimulus

| Test | Shape | Aimed at |
|---|---|---|
| `rnd_01_balanced` | 50% write, 50% read | Middle levels |
| `rnd_02_write_heavy` | 80% / 30% | Full and overflow |
| `rnd_03_read_heavy` | 30% / 80% | Empty and underflow |
| `rnd_04_burst` | Runs of up to `2*DEPTH+2` cycles, and idle gaps | Full sweeps |
| `rnd_05_boundary` | Steered to hover at full, then at empty | Flag edges |
| `rnd_06_random_resets` | Changing mix, 2% reset per cycle | Reset in any state |

Each runs 3,000 cycles with seeds 1 to 5. At `DEPTH = 32` that is many complete fills and drains; longer runs would mostly repeat states already covered, and the formal proof covers the rest. Random data is a corner pattern one time in four.

This is seeded Python randomization. Only `tb_fifo_crv.sv` is SystemVerilog constrained-random.

## 9. Parameter configurations

| Width x depth | Why |
|---|---|
| 8 x 16 | Default |
| 8 x 4, 16 x 8, 32 x 32 | Power-of-two depths, several widths |
| 8 x 5, 8 x 3, 12 x 10, 64 x 7 | Non-power-of-two depths; 64 is the widest |
| 1 x 2 | Minimum width |
| 8 x 1 | Minimum depth |

## 10. Closure criteria

1. Every executed test passes in every configuration, and lint is clean.
2. Every requirement has passing evidence in `requirements_traceability.csv`.
3. Every reachable functional bin is hit in every configuration.
4. Every code coverage miss is explained in [results analysis](results_analysis.md).
5. Every assertion was triggered and none failed.
6. Every real injected fault is detected, and any survivor is explained.
7. All proof tasks pass and all cover targets are reached.

Status words: PASS, FAIL, BLOCKED (could not run), NOT RUN, NOT APPLICABLE (the configuration lacks the needed property). Meeting these criteria is strong evidence, not a guarantee of correctness.
