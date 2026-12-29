# Installation

The tools come from one download, OSS CAD Suite (Verilator, Icarus, Yosys, SymbiYosys, solvers, nextpnr, slang and GTKWave), pinned to the 2026-12-28 release. Python packages are pinned in `requirements.txt`.

## Windows: use WSL2

Verilator compiles C++ and cocotb loads a shared Python library. Both are routine on Linux and fragile on native Windows, so WSL2 is the recommended route. CI uses the same Linux steps.

> These Windows steps have **not** been run on the author's Windows PC. The Linux part was run on Ubuntu 24.04.

1. Check for an existing installation in PowerShell: `wsl --list --verbose`. If Ubuntu is listed with version 2, skip step 2.
2. In PowerShell as administrator, run `wsl --install -d Ubuntu-24.04`, restart, and choose a Linux user name.
3. Open the Ubuntu terminal and follow the Linux steps. Work in `~/`, not `/mnt/c/`, which is much slower.

## Linux (Ubuntu 24.04)

```bash
sudo apt update && sudo apt install -y build-essential ccache curl git make python3-venv python3-dev

# tools, about 2 GB unpacked
mkdir -p ~/tools && cd ~/tools
curl -LO https://github.com/YosysHQ/oss-cad-suite-build/releases/download/2026-12-28/oss-cad-suite-linux-x64-20261228.tgz
echo "a53bd7a7a214228a779a950a3f898351da4f3382627d38e610020d1ec5f5b4e1  oss-cad-suite-linux-x64-20261228.tgz" | sha256sum -c
tar xzf oss-cad-suite-linux-x64-20261228.tgz

# project
git clone https://github.com/pavani88-web/systemverilog-fifo-design-verification.git
cd systemverilog-fifo-design-verification
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt

# needed in every new terminal, after activating .venv
export PATH=~/tools/oss-cad-suite/bin:$PATH
```

Add only `bin/` to `PATH`. Do not `source` the suite's `environment` script: it replaces `python3` with a bundled copy that does not have the pinned packages.

Check: `verilator --version` should print 5.055, then run `make smoke`.

## Problems

| Symptom | Cause |
|---|---|
| `verilator is not on PATH` | The `export PATH` line was not run in this terminal |
| `No module named cocotb` | `.venv` is not active, or the suite's `environment` script was sourced |
| Verilator syntax or `covergroup` errors | An older Verilator, such as Ubuntu's 5.020, is first on `PATH` |
| GTKWave window does not open | WSLg is needed: run `wsl --update` in PowerShell |
