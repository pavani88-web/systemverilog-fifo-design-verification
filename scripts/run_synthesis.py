#!/usr/bin/env python3
"""Synthesis study with Yosys, plus place and route for two FPGA families.

  generic   technology-independent gates; compares hardware growth
  iCE40     HX8K-CT256, nextpnr-ice40
  ECP5      LFE5U-25F-CABGA381, nextpnr-ecp5
FPGA numbers come from real place-and-route runs, but pins are unconstrained and
no board was used, so Fmax is the tool's register-to-register estimate only.
"""

import json
import re
import statistics
import sys
from concurrent.futures import ProcessPoolExecutor

from fifo_sim import BUILD, REPORTS, RTL, git_state, run, tool_versions, write_csv, write_json

GENERIC = [(8, 1), (8, 4), (8, 5), (8, 8), (8, 15), (8, 16), (8, 32), (8, 64), (16, 16), (32, 16)]
FPGA = [(8, 5), (8, 16), (8, 64), (32, 16), (8, 512)]
SEEDS = (1, 2, 3)
OUT = BUILD / "synth"


def yosys(script, log):
    r = run(["yosys", "-p", script])
    log.write_text(r.stdout + r.stderr)
    if r.returncode:
        raise RuntimeError(f"yosys failed, see {log}")
    return r.stdout


def cells(path):
    d = json.loads(path.read_text())["design"]
    return d.get("num_cells_by_type", {})


def generic(cfg):
    w, d = cfg
    tag = f"generic_w{w}_d{d}"
    pre, post = OUT / f"{tag}_rtl.json", OUT / f"{tag}_gates.json"
    text = yosys(f"read_verilog -sv {RTL}; chparam -set DATA_WIDTH {w} -set DEPTH {d} sync_fifo; "
                 f"hierarchy -check -top sync_fifo; proc; check -assert; opt; memory -nomap; opt -full; "
                 f"tee -q -o {pre} stat -json; "
                 f"synth -flatten -top sync_fifo; check -assert; tee -q -o {post} stat -json", OUT / f"{tag}.log")
    rtl, gates = cells(pre), cells(post)
    ptr, occ = (d - 1).bit_length(), d.bit_length()   # DEPTH=1: pointers are constant, removed
    ff = sum(v for k, v in gates.items() if "DFF" in k)
    return {"data_width": w, "depth": d, "cells": sum(gates.values()), "flip_flops": ff,
            "expected_flip_flops": w * d + w + 2 * ptr + occ + 3,
            "muxes": sum(v for k, v in gates.items() if "MUX" in k),
            "other_logic": sum(v for k, v in gates.items() if "DFF" not in k and "MUX" not in k),
            "latches": sum(v for k, v in gates.items() if "LATCH" in k.upper()),
            "memory_bits": w * d, "rtl_cells": rtl,
            "warnings": len(re.findall(r"^Warning:", text, re.M))}


def fpga(args):
    fam, (w, d) = args
    tag = f"{fam}_w{w}_d{d}"
    net = OUT / f"{tag}.json"
    synth = "synth_ice40" if fam == "ice40" else "synth_ecp5"
    yosys(f"read_verilog -sv {RTL}; chparam -set DATA_WIDTH {w} -set DEPTH {d} sync_fifo; "
          f"{synth} -top sync_fifo -json {net}", OUT / f"{tag}.log")
    fmax, util = [], {}
    for s in SEEDS:
        rep = OUT / f"{tag}_s{s}_report.json"
        cmd = (["nextpnr-ice40", "--hx8k", "--package", "ct256", "--pcf-allow-unconstrained"]
               if fam == "ice40" else
               ["nextpnr-ecp5", "--25k", "--package", "CABGA381", "--lpf-allow-unconstrained"])
        r = run([*cmd, "--json", net, "--seed", s, "--freq", 100, "--report", rep])
        (OUT / f"{tag}_s{s}.log").write_text(r.stdout + r.stderr)
        if r.returncode:
            return {"family": fam, "data_width": w, "depth": d, "status": "FAILED",
                    "message": r.stderr.strip().splitlines()[-1][:200]}
        j = json.loads(rep.read_text())
        fmax += [round(v["achieved"], 1) for v in j["fmax"].values()]
        util = {k: v["used"] for k, v in j["utilization"].items() if v["used"]}
    return {"family": fam, "data_width": w, "depth": d, "status": "ROUTED", "utilization": util,
            "fmax_mhz_per_seed": fmax, "fmax_mhz_median": statistics.median(fmax) if fmax else None}


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    with ProcessPoolExecutor() as ex:
        g = list(ex.map(generic, GENERIC))
        f = list(ex.map(fpga, [(fam, c) for fam in ("ice40", "ecp5") for c in FPGA]))
    for r in g:
        print({k: v for k, v in r.items() if k != "rtl_cells"})
    for r in f:
        print(r)
    v = tool_versions()
    write_json(REPORTS / "synthesis.json", {
        "git": git_state(), "tools": {k: v[k] for k in ("yosys", "nextpnr-ice40", "nextpnr-ecp5")},
        "devices": {"ice40": "iCE40HX8K-CT256", "ecp5": "LFE5U-25F-CABGA381"},
        "place_and_route_seeds": SEEDS, "generic": g, "fpga": f})
    write_csv(REPORTS / "synthesis.csv", g, ["data_width", "depth", "cells", "flip_flops",
              "expected_flip_flops", "muxes", "other_logic", "latches", "warnings"])
    bad = [r for r in g if r["latches"] or r["flip_flops"] != r["expected_flip_flops"]]
    bad += [r for r in f if r["status"] != "ROUTED"]
    for r in bad:
        print("UNEXPECTED:", r)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
