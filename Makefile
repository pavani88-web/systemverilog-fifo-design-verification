# Tools must be on PATH: see docs/installation.md. Every target returns nonzero on failure.
PY ?= python3

.PHONY: help all lint compile unit directed random regression smoke coverage mutation formal synth waves report check clean

help:
	@echo "make lint        lint RTL with Verilator, Icarus and slang"
	@echo "make compile     compile RTL and testbench at the default size"
	@echo "make unit        test the reference model and scoreboard (pytest)"
	@echo "make directed    directed tests, all configurations"
	@echo "make random      randomized tests, all configurations and seeds"
	@echo "make smoke       short regression, 3 configurations"
	@echo "make regression  full regression, also produces all coverage data"
	@echo "make mutation    fault injection"
	@echo "make formal      proofs with SymbiYosys"
	@echo "make synth       Yosys synthesis and nextpnr place and route"
	@echo "make waves       VCD files and timing diagrams"
	@echo "make report      traceability matrix and HTML report"
	@echo "make all         everything above, in order"

all: lint unit regression mutation formal synth waves check

lint:
	$(PY) scripts/run_lint.py
compile:
	$(PY) scripts/run_regression.py --suite tb_fifo_verilator --suite tb_fifo_icarus --config 8x16 --seed 1
unit:
	$(PY) -m pytest -q tests/unit
directed:
	$(PY) scripts/run_regression.py --suite test_fifo
random:
	$(PY) scripts/run_regression.py --suite test_fifo_random
smoke:
	$(PY) scripts/run_regression.py --smoke
regression coverage:
	$(PY) scripts/run_regression.py
mutation:
	$(PY) scripts/run_mutations.py
formal:
	$(PY) scripts/run_formal.py
synth:
	$(PY) scripts/run_synthesis.py
waves:
	$(PY) scripts/make_waveforms.py
report:
	$(PY) scripts/generate_report.py
check:
	$(PY) scripts/generate_report.py --check
clean:
	rm -rf build
