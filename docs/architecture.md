# Architecture

## Hardware

```mermaid
flowchart LR
  WR["wr_en, wr_data"] --> WA["Write accept<br/>wr_en AND NOT full"]
  RD["rd_en"] --> RA["Read accept<br/>rd_en AND NOT empty"]
  WA --> WP["Write pointer<br/>wraps at DEPTH-1"]
  RA --> RP["Read pointer<br/>wraps at DEPTH-1"]
  WA --> MEM[("Memory<br/>DEPTH x DATA_WIDTH")]
  WP -- address --> MEM
  RP -- address --> MEM
  MEM --> RR["Read register<br/>rd_data, rd_valid"]
  RA -- enable --> RR
  WA -- "+1" --> OCC["Occupancy counter"]
  RA -- "-1" --> OCC
  OCC --> FL["Compare<br/>0 and DEPTH"]
  FL -- full --> WA
  FL -- empty --> RA
  WA --> ER["Error pulses<br/>overflow, underflow"]
  RA --> ER
```

What each part of `rtl/sync_fifo.sv` becomes in hardware:

| RTL section | Hardware |
|---|---|
| `mem` with a clocked write | An array of `DEPTH x DATA_WIDTH` storage bits plus a write address decoder. An FPGA tool can use block RAM or LUT RAM |
| Registered read port | A `DEPTH`-to-1 multiplexer feeding a `DATA_WIDTH`-bit register with enable |
| Pointers | Two small registers, each with an incrementer, a comparator for the last address, and a mux that selects 0 or +1 |
| Occupancy `case` | A register with an up/down adder |
| `full`, `empty` | Two equality comparators on the occupancy register |
| Accept logic | Two AND gates |
| Error pulses, `rd_valid` | Three flip-flops |

Flip-flop count when memory is built from registers:

```
DEPTH*DATA_WIDTH + DATA_WIDTH + 2*ceil(log2(DEPTH)) + ceil(log2(DEPTH+1)) + 3
```

`scripts/run_synthesis.py` compares this formula with the synthesized netlist for every configuration and fails on any difference. An extra flip-flop would mean state nobody designed, and a missing one would mean logic the tool found redundant.

## Design decisions

| Decision | Reason | Cost |
|---|---|---|
| Occupancy counter instead of an extra pointer bit | Works for any depth, and `occupancy` is a useful output anyway. The extra-bit trick needs a power-of-two depth | One up/down counter |
| Explicit wrap compare | Binary rollover is only correct at power-of-two depths. Mutant M08 shows the failure | One comparator per pointer |
| Flags decoded from the counter, not registered separately | One source of truth, so flags and count cannot disagree | A comparator delay on `full` and `empty` |
| Registered read | Short clock-to-output delay and a match for FPGA block RAM | One cycle of latency |
| Synchronous reset | Simple timing, no reset-release hazard inside the block | Needs a running clock to reset |
| Memory not reset | Allows RAM inference and saves a reset on every storage bit | None visible at the interface |

## Verification environment

```mermaid
flowchart LR
  T["Tests<br/>directed and random"] --> D["Driver"]
  D --> DUT["sync_fifo"]
  DUT --> M["Monitor"]
  A["SVA checker<br/>bound into the DUT"] -.- DUT
  M --> SB["Scoreboard"]
  M --> C["Functional coverage"]
  SB --> RM["Reference model<br/>Python deque"]
  SB --> V["Pass or fail"]
  A --> V
  C --> R["Regression runner"]
  V --> R
  R --> REP["JSON, CSV, HTML"]
```

The monitor reads pins and never sees what the test intended, so a driver bug cannot hide a design bug.

How this maps to UVM, which this project does **not** use:

| Here | UVM counterpart | What UVM adds |
|---|---|---|
| `Request` dataclass, `fifo_txn` class | `uvm_sequence_item` | Factory overrides, field automation |
| Test coroutines | `uvm_sequence` and sequencer | Layering and arbitration |
| `FifoDriver`, `FifoMonitor` | `uvm_driver`, `uvm_monitor` in an agent | Configurable active or passive agents |
| `monitor.subscribers` | `uvm_analysis_port` | Typed TLM connections |
| `FifoScoreboard`, `FifoReferenceModel` | `uvm_scoreboard` and predictor | Standard reporting |
| `FifoCoverage` | `uvm_subscriber` with covergroups | Simulator coverage database |
| `FifoEnv` | `uvm_env` | Phasing and configuration database |
