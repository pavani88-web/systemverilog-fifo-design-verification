# Engineering limitations

## What this evidence is

| Activity | Meaning | Done here |
|---|---|---|
| RTL simulation | Runs the source code as a model | Yes |
| Formal proof | Checks all input sequences against stated properties | Yes, for the sizes listed below |
| Synthesis | Translates RTL to gates | Yes, generic and two FPGA families |
| Place and route | Puts gates on a specific chip | Yes, with unconstrained pins |
| Static timing analysis | Adds up delays on every path | Only nextpnr's built-in estimate |
| Gate-level simulation | Simulates the synthesized netlist | No |
| FPGA validation | Runs on a real board | No |
| ASIC implementation, power | Needs a cell library and flow | No |
| Post-silicon validation | Tests manufactured chips | No |

## Design

- One clock only. It must not be used between clock domains.
- No almost-full or almost-empty flags, no fall-through mode, no error correction.
- At `DEPTH = 1` it moves at most one item every two cycles.

## Verification

- Ten configurations were simulated. Other sizes are expected to work but have not been run.
- The proofs cover `DEPTH` 1, 4 and 5 with 4-bit data, and 16 with 8-bit data. "Unbounded" means unlimited time, not unlimited sizes.
- Verilator is two-state. Unknown-value behaviour is checked only by the Icarus bench.
- The full stack of checkers (cocotb, SVA) runs on Verilator only.
- The assertion checker and the scoreboard share one author, so a misreading of the specification could be in both.
- 21 injected faults is a hand-picked sample. The detection rate describes that sample, not all possible bugs.
- Setup and hold behaviour, glitches and clock jitter are outside RTL simulation.
- The environment is not UVM.

## FPGA numbers

Fmax is nextpnr's register-to-register estimate. It varies by tens of MHz between placement seeds, so all seeds are reported. Input and output paths are not constrained.

## Possible extensions, none implemented

| Extension | Value |
|---|---|
| Asynchronous FIFO with Gray-code pointers | Highest: adds clock domain crossing, the most common interview follow-up |
| UVM version of the environment | High for verification roles |
| AXI-Stream wrapper | Medium: shows protocol knowledge |
| Almost-full and almost-empty thresholds | Small change, commonly used |
| FPGA board demo | Medium for validation roles; needs a board |
