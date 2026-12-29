# Project status

| Area | Status |
|---|---|
| Specification, architecture, verification plan | Done |
| RTL, lint-clean in three tools | Done |
| Cocotb environment, 35 directed and 6 random tests | Done, executed |
| SystemVerilog benches: portable and constrained-random | Done, executed |
| Concurrent assertions | Done, executed on Verilator |
| Functional and code coverage | Done, gaps explained in `docs/results_analysis.md` |
| Fault injection | Done, executed |
| Formal proofs | Done, executed at DEPTH 1, 4, 5 and 16 |
| Synthesis, iCE40 and ECP5 place and route | Done, executed |
| Reports and documentation | Done |
| GitHub Actions | See the Actions tab for the current state |

## Open

- License: the owner has not chosen one, so none is included. Until then, others have no permission to reuse the code.
- Windows (WSL2) instructions have not been run on the author's PC.

## Not done, not claimed

FPGA board test, gate-level simulation, power analysis, ASIC flow, UVM, asynchronous FIFO.
