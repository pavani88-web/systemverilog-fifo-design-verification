# Design specification: `sync_fifo`

A FIFO (first in, first out) is a small hardware queue. One block writes into it, another reads from it, and data comes out in the order it went in. It absorbs short differences in speed between the two. "Synchronous" means both sides use the same clock.

## 1. Parameters

| Parameter | Default | Legal values | Notes |
|---|---|---|---|
| `DATA_WIDTH` | 8 | 1 or more | Bits per entry |
| `DEPTH` | 16 | 1 or more | Entries. Does not need to be a power of two |

A value of 0 stops elaboration in Verilator and slang. Widths are derived inside the module:

- `OCC_W = $clog2(DEPTH + 1)`: occupancy must represent 0 through `DEPTH`, which is `DEPTH + 1` values.
- `PTR_W = (DEPTH > 1) ? $clog2(DEPTH) : 1`: a zero-width pointer is not legal, so `DEPTH = 1` keeps one constant bit, which synthesis removes.

Verified configurations are listed in the [verification plan](verification_plan.md#9-parameter-configurations). Other legal values are expected to work but were not run.

## 2. Interface

| Signal | Direction | Width | Meaning |
|---|---|---|---|
| `clk` | in | 1 | Everything happens on the rising edge |
| `rst_n` | in | 1 | Synchronous, active low |
| `wr_en`, `wr_data` | in | 1, `DATA_WIDTH` | Write request and data |
| `rd_en` | in | 1 | Read request |
| `rd_data` | out | `DATA_WIDTH` | Registered. Holds the last value read |
| `rd_valid` | out | 1 | `rd_data` was loaded by the edge that just happened |
| `full`, `empty` | out | 1 | Level flags, decoded from `occupancy` |
| `occupancy` | out | `OCC_W` | Number of stored entries |
| `overflow` | out | 1 | One-cycle pulse: the last edge rejected a write |
| `underflow` | out | 1 | One-cycle pulse: the last edge rejected a read |

`rd_valid` was added to the requested interface. Without it, a consumer has to remember whether its own request was accepted. Every output depends only on registers, so no input can reach an output combinationally.

## 3. Transaction behaviour

"Before" is the state just before a rising edge with `rst_n = 1`. This table is the full policy.

| Before | `wr_en` | `rd_en` | Write | Read | Occupancy | `overflow` | `underflow` |
|---|---|---|---|---|---|---|---|
| any | 0 | 0 | none | none | same | 0 | 0 |
| not full | 1 | 0 | accepted | none | +1 | 0 | 0 |
| not empty | 0 | 1 | none | accepted | -1 | 0 | 0 |
| neither full nor empty | 1 | 1 | accepted | accepted | same | 0 | 0 |
| **full** | 1 | 0 | **rejected** | none | same | 1 | 0 |
| **full** | 1 | 1 | **rejected** | accepted | -1 | 1 | 0 |
| **empty** | 0 | 1 | none | **rejected** | same | 0 | 1 |
| **empty** | 1 | 1 | accepted | **rejected** | +1 | 0 | 1 |

**Why this policy.** Each side looks only at its own flag, so `wr_accept` never depends on `rd_en`. A policy that accepts a write while full when a read is also present saves one cycle, but it adds a combinational path from the consumer's request to the producer's accept logic. That path is a common timing problem when blocks are chained. The cost of the choice here: a FIFO held full and driven with both requests alternates between `DEPTH` and `DEPTH - 1`, and `DEPTH = 1` moves at most one item every two cycles.

## 4. Read timing

Latency is one clock edge. If `rd_en = 1` and `empty = 0` going into edge *n*, then `rd_data` is the oldest entry and `rd_valid = 1` right after edge *n*. The FIFO is **not** first-word fall-through: after a write into an empty FIFO, `rd_data` stays unchanged until a read is accepted.

![Read latency](../waveforms/read_latency.png)

## 5. Reset

Reset is sampled on the rising edge. One edge with `rst_n = 0` gives: `occupancy = 0`, `empty = 1`, `full = 0`, both pointers 0, `rd_data = 0`, `rd_valid = overflow = underflow = 0`. Requests during reset are ignored and raise no error pulse. Memory contents are not cleared, because no entry can be read before it is written again.

Before the first reset edge the outputs are undefined.

## 6. Equations

```
wr_accept = wr_en & !full             rd_accept = rd_en & !empty
full      = (occupancy == DEPTH)      empty     = (occupancy == 0)

occupancy' = occupancy + wr_accept - rd_accept
wr_ptr'    = wr_accept ? (wr_ptr == DEPTH-1 ? 0 : wr_ptr + 1) : wr_ptr
rd_ptr'    = rd_accept ? (rd_ptr == DEPTH-1 ? 0 : rd_ptr + 1) : rd_ptr

invariant: (rd_ptr + occupancy) mod DEPTH == wr_ptr
```

The two pointers are equal only when the FIFO is full or empty, and in both cases only one side can be accepted. So a write and a read never touch the same memory location on the same edge, and the memory's read-during-write behaviour does not matter. This is proven formally (`a_no_collide`).

## 7. Requirements and acceptance criteria

| ID | Requirement | Accepted when |
|---|---|---|
| REQ-001 | `DATA_WIDTH` and `DEPTH` set entry size and entry count | Every data bit is stored and exactly `DEPTH` writes are accepted |
| REQ-002 | Any value of 1 or more works, 0 is rejected at elaboration | Suites pass at non-power-of-two depths and at 1; tools report an error for 0 |
| REQ-010 | One reset edge gives the state in section 5 | All outputs match after one edge |
| REQ-011 | Reset overrides requests | No accept and no error pulse during reset |
| REQ-012 | Reset acts only on a clock edge | Outputs do not move when `rst_n` falls between edges |
| REQ-020 | Write accepted when not full | Occupancy rises and data is later read back |
| REQ-021 | Read accepted when not empty | Occupancy falls and `rd_valid` pulses |
| REQ-022 | FIFO order, no loss, duplication or corruption | Output sequence equals accepted input sequence |
| REQ-023 | Read latency is one edge | Old data just before the edge, new data just after |
| REQ-024 | Without an accepted read, `rd_data` holds and `rd_valid` is 0 | Matches on every cycle |
| REQ-025 | No bypass from `wr_data` to `rd_data` | A write into an empty FIFO leaves `rd_data` unchanged |
| REQ-030 | Both requests accepted when neither full nor empty | Occupancy holds, both transfers happen |
| REQ-031 | Both requests when full | Read accepted, write rejected, `overflow` |
| REQ-032 | Both requests when empty | Write accepted, read rejected, `underflow` |
| REQ-040 | `occupancy` equals stored entries, 0 to `DEPTH` | Equals the reference queue length on every cycle |
| REQ-041 | `full` exactly at `DEPTH` | Equality on every cycle |
| REQ-042 | `empty` exactly at 0 | Equality on every cycle |
| REQ-043 | `full` and `empty` never both 1 | Never observed, and proven |
| REQ-050 | `overflow` pulses once per rejected write | High for exactly the cycle after each rejection |
| REQ-051 | `underflow` pulses once per rejected read | Same |
| REQ-052 | A rejected write changes nothing stored | Contents read back intact |
| REQ-053 | A rejected read does not advance the read side | Next accepted read returns the right entry |
| REQ-060 | Write pointer wraps after `DEPTH - 1` | Data correct across the wrap |
| REQ-061 | Read pointer wraps after `DEPTH - 1` | Same |
| REQ-062 | Memory is never addressed out of range | Pointers stay below `DEPTH`, proven |
| REQ-070 | Idle cycles change nothing | Outputs stable while `wr_data` toggles |
| REQ-080 | Synthesizable | No latches or loops, flip-flop count equals the formula in [architecture](architecture.md) |

## 8. Assumptions

- `wr_en`, `rd_en`, `wr_data` and `rst_n` are synchronous to `clk` and meet setup and hold.
- Both sides share one clock. This design must not be used to cross clock domains.
- The user applies at least one reset edge before use.
- There is no error correction, parity, or protection against bit flips.
