"""Shared helpers: tool discovery, building, and running one cocotb simulation."""

import csv
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BUILD = ROOT / "build"
REPORTS = ROOT / "reports"
RTL = ROOT / "rtl" / "sync_fifo.sv"
sys.path.insert(0, str(ROOT / "tests"))   # the cocotb runner hands sys.path to the simulator
SVA = ROOT / "tb" / "fifo_assertions.sv"

# (DATA_WIDTH, DEPTH). Why each one is here: docs/verification_plan.md section 9.
CONFIGS = [(8, 16), (8, 4), (16, 8), (32, 32), (8, 5), (8, 3), (12, 10), (1, 2), (8, 1), (64, 7)]
SMOKE_CONFIGS = [(8, 16), (8, 5), (8, 1)]


# These simulations are short, so compiling the C++ quickly beats running it fast.
FAST_BUILD = "OPT_FAST=-O0 OPT_SLOW=-O0 OPT_GLOBAL=-O0"


@dataclass(frozen=True)
class Job:
    width: int
    depth: int
    module: str        # cocotb test module
    seed: int

    @property
    def config(self):
        return f"w{self.width}_d{self.depth}"

    @property
    def name(self):
        return f"{self.module}_{self.config}_s{self.seed}"


if shutil.which("ccache"):
    os.environ.setdefault("OBJCACHE", "ccache")   # Verilator's makefiles honour this


def run(cmd, **kw):
    return subprocess.run([str(c) for c in cmd], capture_output=True, text=True, **kw)


def tool_versions():
    def first(cmd, pat=r".*"):
        try:
            r = run(cmd)
        except FileNotFoundError:
            return "NOT AVAILABLE"
        text = (r.stdout or r.stderr).strip()
        m = re.search(pat, text)
        return m.group(0).strip() if m else "NOT AVAILABLE"

    import cocotb
    return {
        "verilator": first(["verilator", "--version"]),
        "iverilog": first(["iverilog", "-V"]),
        "yosys": first(["yosys", "-V"]),
        "sby": first(["sby", "--version"]),
        "nextpnr-ice40": first(["nextpnr-ice40", "--version"]),
        "nextpnr-ecp5": first(["nextpnr-ecp5", "--version"]),
        "cocotb": cocotb.__version__,
        "python": sys.version.split()[0],
    }


def git_state():
    head = run(["git", "rev-parse", "HEAD"], cwd=ROOT).stdout.strip() or "NOT AVAILABLE"
    dirty = run(["git", "status", "--porcelain", "--", "rtl", "tb", "tests", "scripts",
                 "formal", "mutations", "synthesis"], cwd=ROOT).stdout.strip()
    digest = hashlib.sha256(RTL.read_bytes()).hexdigest()[:16]
    return {"commit": head, "sources_modified": bool(dirty), "rtl_sha256_16": digest}


def build(width, depth, out: Path, rtl: Path = RTL, coverage=False, waves=False):
    """Compile RTL + bound SVA with Verilator for cocotb. Returns (ok, log path)."""
    from cocotb_tools.runner import get_runner
    out.mkdir(parents=True, exist_ok=True)
    args = ["-Wall", "--assert", "--timing", "-Wno-fatal"]
    if coverage:
        args += ["--coverage-line", "--coverage-toggle", "--coverage-expr", "--coverage-user",
                 "--coverage-max-width", "4096"]   # default 256 would silently skip large memories
    if waves:
        args += ["--trace-vcd", "--trace-structs"]   # FST would need the lz4 headers
    args += ["-MAKEFLAGS", FAST_BUILD]
    log = out / "build.log"
    runner = get_runner("verilator")
    try:
        runner.build(sources=[rtl, SVA], hdl_toplevel="sync_fifo",
                     parameters={"DATA_WIDTH": width, "DEPTH": depth}, build_args=args,
                     build_dir=out, always=True, waves=waves, log_file=log)
        return True, log
    except (SystemExit, RuntimeError, subprocess.CalledProcessError):
        return False, log


def simulate(job: Job, build_dir: Path, run_dir: Path, tests=None, cycles=None, waves=False):
    """Run one cocotb module once. Returns a list of per-test result dicts."""
    from cocotb_tools.runner import get_runner
    if run_dir.exists():
        shutil.rmtree(run_dir)
    run_dir.mkdir(parents=True)
    env = {"FIFO_DATA_WIDTH": str(job.width), "FIFO_DEPTH": str(job.depth),
           "FIFO_COVERAGE_DIR": str(run_dir / "fcov")}
    if cycles:
        env["FIFO_RANDOM_CYCLES"] = str(cycles)
    log, xml = run_dir / "sim.log", run_dir / "results.xml"
    start = time.monotonic()
    crash = ""
    try:
        get_runner("verilator").test(
            hdl_toplevel="sync_fifo", hdl_toplevel_lang="verilog",
            test_module=job.module, build_dir=build_dir,
            test_dir=run_dir, seed=job.seed, extra_env=env, results_xml=str(xml),
            test_filter=tests, waves=waves, log_file=log)
    except (SystemExit, RuntimeError, subprocess.CalledProcessError) as e:
        crash = str(e)
    elapsed = time.monotonic() - start
    base = {"config": job.config, "data_width": job.width, "depth": job.depth, "seed": job.seed,
            "suite": job.module, "log": str(log.relative_to(ROOT))}
    results = []
    if xml.exists():
        for tc in ET.parse(xml).iter("testcase"):
            fail = next((x for x in tc if x.tag in ("failure", "error")), None)
            status = ("FAIL" if fail is not None else
                      "NOT APPLICABLE" if tc.find("skipped") is not None else "PASS")
            why = "" if fail is None else (fail.get("error_msg") or fail.get("message") or fail.text or "failed")
            results.append(dict(base, test=tc.get("name"), status=status,
                                seconds=round(float(tc.get("time", 0)), 3),
                                message=" ".join(why.split())[:300]))
    if not results:
        results = [dict(base, test="(simulation)", status="FAIL", seconds=round(elapsed, 3),
                        message=f"no results written: {crash}"[:300])]
    return results


def reproduce_command(r):
    return (f"python scripts/run_regression.py --config {r['data_width']}x{r['depth']} "
            f"--suite {r['suite']} --seed {r['seed']} --test {r['test']} --waves")


def write_json(path: Path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, indent=1) + "\n")


def write_csv(path: Path, rows, cols):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="") as f:
        w = csv.DictWriter(f, cols, extrasaction="ignore", lineterminator="\n")
        w.writeheader()
        w.writerows(rows)
