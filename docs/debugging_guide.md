# Waveform debugging guide

## Look at a waveform

```bash
gtkwave waveforms/baseline.vcd waveforms/fifo.gtkw     # saved signal list
```

![GTKWave showing waveforms/baseline.vcd](../assets/gtkwave_baseline.png)

`tb_waves.sv` uses a 4-entry FIFO, and rising edges are at 5, 15, 25 ns and so on (edge *n* is at `5 + 10n` ns). Inputs change 1 ns after an edge.

![Annotated scenario](../waveforms/overview.png)

| Edge | Event | What to see |
|---|---|---|
| 0, 1 | Reset | X becomes 0 after the first edge; `empty` is 1 |
| 2 | Write A1 | Occupancy 0 to 1, `wr_ptr` 0 to 1, `rd_data` unchanged |
| 3 | Read | `rd_data` = A1 and `rd_valid` = 1 right after the edge |
| 4 | Read while empty | `underflow` pulse, `rd_ptr` does not move |
| 5 to 8 | Four writes | `wr_ptr` goes 1, 2, 3, 0, 1; `full` rises after edge 8 |
| 9 | Write EE while full | `overflow` pulse, occupancy stays 4 |
| 10 | Both while full | B1 read, EF rejected, occupancy 3 |
| 11 | Both, 3 entries | B2 read, C1 stored, occupancy stays 3 |
| 12 to 14 | Drain | `rd_ptr` wraps 3 to 0 at edge 12 |
| 15 | Both while empty | D1 stored, read rejected |

## Reproduce a failing test

A failing regression prints the exact command. For example:

```bash
python scripts/run_regression.py --config 8x5 --suite test_fifo_random --seed 3 --test rnd_04_burst --waves
gtkwave build/runs/test_fifo_random_w8_d5_s3/dump.fst
```

The same seed and test name always give the same stimulus.

## Read a scoreboard message

```
[SCOREBOARD-FAIL] cycle=13 check=occupancy expected=5 actual=6 seed=1
```

1. Convert the cycle to time: the monitor samples cycle *n* at `4 ns` for *n* = 0 and at `10n` ns after that, counted from the start of that test. In a multi-test run, add the test's start time shown in the log.
2. The outputs at cycle *n* come from the edge before it. Look at the **inputs** one cycle earlier.
3. Trust the first mismatch. Later ones are usually consequences.

`stream_order` messages carry a diagnosis: `dropped_or_reordered`, `duplicated` or `corrupted`.

## Read an assertion message

`[SVA-FAIL] AP_WPTR_WRAP` names the broken rule. Assertions look inside the design, so they often point closer to the cause than the scoreboard, which sees only the pins.

## Worked example: fault M09, no overflow protection

![Fault M09](../waveforms/fault_M09.png)

- **Symptom:** the first read returns EE. B1 was expected.
- **Step back:** occupancy reads 5 in a 4-entry FIFO after edge 9, so the fault is older than the bad read.
- **Step back again:** at edge 9, `full` is 1 and `wr_en` is 1, yet `wr_ptr` moves from 1 to 2. A rejected write must not move the pointer.
- **Cause:** `wr_accept` is missing `!full`. The write landed on B1, the oldest entry, because `wr_ptr == rd_ptr` when full.
- **Compare** with `full_boundary.png`, the same edges on the correct design.
