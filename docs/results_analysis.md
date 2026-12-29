# Results analysis

What the results mean. Raw data is in `reports/`, and the full tables are in `reports/verification_report.html`.

## Coverage

**Functional coverage** reaches every reachable bin in all ten configurations. The more useful question is which stimulus was needed:

- Directed tests alone miss "reset while empty and idle" in every configuration, because each directed reset test does something first. At 32 x 32 they also miss both requests at the almost-full level. Random tests fill these in.
- Random tests alone miss resets at almost-full or full levels in the deepest configurations (32 x 32 and 12 x 10). A 2% reset chance rarely lands on a level the FIFO seldom visits. TC_020 covers it by construction.

Neither style is enough alone at the larger depths. This was measured from the same runs by merging each suite separately (`missed_by_directed_alone` and `missed_by_random_alone` in `functional_coverage.json`).

**Code coverage misses occur only at `DEPTH = 1`:**

| Missed point | Why it cannot be hit |
|---|---|
| `wr_ptr == LAST_PTR` is false, and the same for `rd_ptr` | The only location is also the last one |
| `wr_ptr[0]` and `rd_ptr[0]` toggling | A pointer to one location never moves |

These are structural. Synthesis agrees: it removes both pointers at `DEPTH = 1`.

Verilator skips toggle coverage for signals wider than 256 bits by default, which would silently drop the larger memories. The build raises that limit so every memory bit is counted.

## Fault injection

Each of the 21 real defects is caught by directed tests, by random tests, by the scoreboard and by assertions. Three results are worth explaining:

- **M08, read pointer without explicit wrap.** Passes every test at 8 x 16 and fails at 8 x 5. At a power-of-two depth the defect does not exist, because binary rollover is correct there. A plan that tested only the default size would have missed it.
- **M05, M07, M14 and M19 are invisible at `DEPTH = 1`.** With one location there is no simultaneous accept, no pointer movement and no order to swap. A small configuration is fast, but it hides bugs.
- **M22 survives, and should.** It writes memory on every non-full cycle, even without a request. The write goes to the next free location, which is overwritten before it can be read. Tests cannot see it, and the ordering property also holds for it in bounded checking. It is reported as equivalent and left out of the detection rate. It would still waste power.

M15 (asynchronous reset) is caught in simulation only. The formal model has one clock and no notion of time between edges.

The rate describes 21 hand-picked defects. It is not an estimate of all possible bugs.

## Formal verification

| Method | What a pass means |
|---|---|
| `prove` (k-induction) | True for every input sequence of any length, at that `DEPTH` and `DATA_WIDTH` |
| `bmc` (bounded) | No violation within 25 cycles of reset |
| `cover` | The situation is reachable, so the proofs are not vacuous |

The only assumption is that reset is low in the first cycle. The ordering proof follows one arbitrary entry from write to read (comments in `formal/fifo_formal.sv`). Two helper invariants, `h_ahead` and `h_slot`, let induction succeed, and they are proven too. Running the same properties on the faulty variants gives counterexamples, which shows the properties are connected to the design.

## Synthesis

- **Storage dominates.** At 8 x 64, 512 of 542 flip-flops are memory. Pointers and counter grow with the logarithm of depth.
- **Flip-flop counts equal the hand-derived formula** in every configuration, with no latches.
- **Non-power-of-two depths are not free.** 8 x 15 has fewer flip-flops than 8 x 16 but more cells (423 against 402), because the wrap compare and an irregular read multiplexer do not simplify.
- **`DEPTH = 1` first came out two flip-flops below the formula.** The cause was the formula: the pointers are constant there and are removed. The expected count was corrected for that case.
- **On an FPGA the memory moves out of flip-flops.** At 8 x 16, iCE40 uses one block RAM and ECP5 uses LUT RAM.
- **Fmax varies between placement seeds**, sometimes by 60 MHz. One number from one run would mislead, so all three are reported. The critical path starts at the occupancy register and goes through the next-value logic.

## Problems found while building this

Real issues from development, all in the verification code. No RTL defect was found by the finished environment.

| Symptom | Cause | Fix |
|---|---|---|
| TC_001 failed with "scoreboard checked zero cycles" | The monitor sampled on falling edges, but the first clock event is a rising edge, so the first reset cycle was never seen | Sample the first cycle explicitly |
| Every assertion failure was named `AP_NAME` | A macro turned the literal text, not its argument, into a string. Passing runs looked normal; the mutation logs exposed it | Correct token pasting, and the runner now rejects unknown assertion names |
| A reset cover target was reached at step 2 | The solver started from an arbitrary state before reset, so the target was met without real operation | Require two clock edges first |
| Two waveform captions marked wraps one edge late | Written from memory, not from the picture | Checked against the VCD |
| `--waves` failed to compile | Verilator's FST writer needs lz4 headers that the tool bundle does not include | Write VCD instead; CI now runs one waveform replay |
