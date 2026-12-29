#!/usr/bin/env python3
"""Lint the RTL with three independent front ends, and check that illegal
parameters are rejected. Any warning counts as a failure."""

import sys

from fifo_sim import BUILD, CONFIGS, REPORTS, RTL, git_state, run, write_json


def main():
    rows = []
    BUILD.mkdir(exist_ok=True)
    for w, d in CONFIGS:
        for tool, cmd in {
            "verilator -Wall": ["verilator", "--lint-only", "-Wall", f"-GDATA_WIDTH={w}", f"-GDEPTH={d}", RTL],
            "iverilog -Wall": ["iverilog", "-g2012", "-Wall", f"-Psync_fifo.DATA_WIDTH={w}",
                               f"-Psync_fifo.DEPTH={d}", "-o", BUILD / "lint.vvp", RTL],
            "slang -Weverything": ["slang", "-Weverything", "-Werror", f"-GDATA_WIDTH={w}", f"-GDEPTH={d}", RTL],
        }.items():
            r = run(cmd)
            text = r.stdout + r.stderr
            clean = r.returncode == 0 and "warning:" not in text.lower() and "%Warning" not in text
            rows.append({"check": tool, "config": f"w{w}_d{d}", "status": "PASS" if clean else "FAIL",
                         "message": "" if clean else text[:500]})
    for w, d in ((8, 0), (0, 8)):      # these MUST fail
        for tool, cmd in {
            "verilator rejects": ["verilator", "--lint-only", f"-GDATA_WIDTH={w}", f"-GDEPTH={d}", RTL],
            "slang rejects": ["slang", f"-GDATA_WIDTH={w}", f"-GDEPTH={d}", RTL],
        }.items():
            rejected = run(cmd).returncode != 0
            rows.append({"check": tool, "config": f"w{w}_d{d}", "status": "PASS" if rejected else "FAIL",
                         "message": "" if rejected else "illegal parameter was accepted"})
    bad = [r for r in rows if r["status"] == "FAIL"]
    for r in bad:
        print("FAIL", r["check"], r["config"], r["message"])
    print(f"lint: {len(rows) - len(bad)}/{len(rows)} checks clean")
    write_json(REPORTS / "lint.json", {"git": git_state(), "checks": rows})
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
