#!/usr/bin/env python3
"""Regression runner: builds every configuration, runs every suite, saves results.

  python scripts/run_regression.py                       full regression
  python scripts/run_regression.py --smoke               short version used by CI pushes
  python scripts/run_regression.py --suite test_fifo --config 8x5 --test tc_032 --waves
                                                         reproduce one test, keep an FST

Exit status: 0 = every executed test passed, 1 = a test failed, 2 = setup problem.
A filtered run (any of --suite/--config/--seed/--test) writes to build/ only, so
it can never overwrite the full-regression evidence in reports/.
"""

import argparse
import re
import shutil
import sys
import time
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from datetime import datetime, timezone
import json
import os

import code_coverage
from fifo_sim import (BUILD, CONFIGS, FAST_BUILD, REPORTS, ROOT, RTL, SMOKE_CONFIGS, SVA, Job,
                      build, git_state, reproduce_command, run, simulate, tool_versions, write_csv, write_json)

SUITES = ("test_fifo", "test_fifo_random", "tb_fifo_icarus", "tb_fifo_verilator",
          "tb_fifo_crv")
COLUMNS = ["suite", "config", "data_width", "depth", "seed", "test", "status", "seconds",
           "message", "log"]


def build_one(args):
    (w, d), waves = args
    ok, log = build(w, d, BUILD / "cocotb" / f"w{w}_d{d}{'_waves' if waves else ''}",
                    coverage=not waves, waves=waves)
    return (w, d), ok, str(log.relative_to(ROOT))


def sim_one(args):
    job, tests, cycles, waves = args
    b = BUILD / "cocotb" / f"{job.config}{'_waves' if waves else ''}"
    return simulate(job, b, BUILD / "runs" / job.name, tests=tests, cycles=cycles, waves=waves)


def sv_one(args):
    """Compile one pure-SystemVerilog testbench configuration, then run each seed."""
    suite, w, d, seeds = args
    out = BUILD / "sv" / f"{suite}_w{w}_d{d}"
    out.mkdir(parents=True, exist_ok=True)
    tb = "tb_fifo_crv" if suite == "tb_fifo_crv" else "tb_fifo"
    src = [RTL, ROOT / "tb" / f"{tb}.sv"]
    if suite == "tb_fifo_icarus":
        exe = ["vvp", "-n", out / "sim.vvp"]
        cmd = ["iverilog", "-g2012", "-Wall", "-Wno-timescale", f"-P{tb}.DATA_WIDTH={w}",
               f"-P{tb}.DEPTH={d}", "-o", out / "sim.vvp", *src]
    else:
        exe = [out / "obj" / f"V{tb}"]
        cmd = ["verilator", "--binary", "--timing", "--assert", "--timescale", "1ns/1ps", "-Wall",
               "-Wno-fatal", "-Wno-PROCASSINIT", "-Wno-DECLFILENAME", "-Wno-UNUSEDSIGNAL",
               "-MAKEFLAGS", FAST_BUILD, f"-GDATA_WIDTH={w}", f"-GDEPTH={d}", "--top", tb, "--Mdir", out / "obj", SVA, *src]
    c = run(cmd)
    (out / "build.log").write_text(c.stdout + c.stderr)
    rows = []
    for seed in seeds:
        log = out / f"sim_s{seed}.log"
        row = {"suite": suite, "config": f"w{w}_d{d}", "data_width": w, "depth": d, "seed": seed,
               "test": tb, "log": str(log.relative_to(ROOT)), "message": ""}
        start = time.monotonic()
        if c.returncode:
            row.update(status="FAIL", message="compilation failed, see build.log", seconds=0)
            rows.append(row)
            continue
        r = run([*exe, f"+SEED={seed}"])
        text = r.stdout + r.stderr
        log.write_text(text)
        ok = r.returncode == 0 and "TB_RESULT: PASS" in text and "[SVA-FAIL]" not in text
        bad = re.search(r"\[(TB|SVA)-FAIL\].*", text)
        row.update(status="PASS" if ok else "FAIL", seconds=round(time.monotonic() - start, 3),
                   message="" if ok else (bad.group(0) if bad else f"exit {r.returncode}"))
        m = re.search(r"TB_COVERAGE: (.*)", text)
        if m:
            row["covergroup"] = dict((k, float(v)) for k, v in re.findall(r"(\w+)=([\d.]+)", m.group(1)))
        rows.append(row)
    return rows


def merge_functional(jobs):
    """Merge the per-test bin counters of these jobs, per configuration."""
    per = {}
    for j in jobs:
        for f in sorted((BUILD / "runs" / j.name / "fcov").glob("*.json")):
            c = json.loads(f.read_text())
            p = per.setdefault(j.config, {"bins": Counter(), "excluded": c["excluded"],
                                          "illegal": Counter(), "cycles": 0, "writes": 0, "reads": 0})
            for k, v in c["bins"].items():
                p["bins"][k] += v
            for k, v in c["illegal"].items():
                p["illegal"][k] += v
            for k in ("cycles", "writes", "reads"):
                p[k] += c[k]
    out = {}
    for cfg, p in per.items():
        hit = sum(1 for v in p["bins"].values() if v)
        out[cfg] = {"hit": hit, "total": len(p["bins"]),
                    "percent": round(100 * hit / len(p["bins"]), 2),
                    "missed": [k for k, v in p["bins"].items() if not v],
                    "cycles": p["cycles"], "writes": p["writes"], "reads": p["reads"],
                    "illegal": dict(p["illegal"]), "excluded": p["excluded"], "bins": dict(p["bins"])}
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("--smoke", action="store_true", help="3 configurations, 1 seed, short random tests")
    ap.add_argument("--suite", choices=SUITES, action="append")
    ap.add_argument("--config", action="append", metavar="WxD", help="for example 8x16")
    ap.add_argument("--seed", type=int, action="append")
    ap.add_argument("--test", help="regular expression, cocotb suites only")
    ap.add_argument("--cycles", type=int, help="cycles per random test")
    ap.add_argument("--waves", action="store_true", help="write dump.fst in each run directory")
    ap.add_argument("--jobs", type=int, default=os.cpu_count())
    a = ap.parse_args()
    for tool in ("verilator", "iverilog"):
        if not shutil.which(tool):
            print(f"error: {tool} is not on PATH (see docs/installation.md)", file=sys.stderr)
            return 2

    partial = bool(a.suite or a.config or a.seed or a.test or a.waves)
    suites = a.suite or list(SUITES)
    configs = ([tuple(int(x) for x in c.lower().split("x")) for c in a.config] if a.config
               else SMOKE_CONFIGS if a.smoke else CONFIGS)
    seeds = a.seed or ([1] if a.smoke else [1, 2, 3, 4, 5])
    cycles = a.cycles or (1000 if a.smoke else 3000)

    jobs = []
    for w, d in configs:
        if "test_fifo" in suites:         # directed tests: one seed is enough
            jobs.append(Job(w, d, "test_fifo", seeds[0]))
        if "test_fifo_random" in suites:
            jobs += [Job(w, d, "test_fifo_random", s) for s in seeds]
    sv = [(s, w, d, seeds) for s in suites if s.startswith("tb_") for w, d in configs
          if not (s == "tb_fifo_crv" and d < 2)]      # its covergroup needs a middle level

    t0 = time.monotonic()
    rows, bad_builds = [], {}
    with ProcessPoolExecutor(a.jobs) as ex:
        sv_f = [ex.submit(sv_one, x) for x in sv]
        if jobs:
            for cfg, ok, log in ex.map(build_one, [(c, a.waves) for c in configs]):
                print(f"build w{cfg[0]}_d{cfg[1]}: {'ok' if ok else 'FAILED, see ' + log}")
                if not ok:
                    bad_builds[cfg] = log
            good = [j for j in jobs if (j.width, j.depth) not in bad_builds]
            for r in ex.map(sim_one, [(j, a.test, cycles, a.waves) for j in good]):
                rows += r
        for f in sv_f:
            rows += f.result()
    for (w, d), log in bad_builds.items():
        rows.append({"suite": "build", "config": f"w{w}_d{d}", "data_width": w, "depth": d, "seed": "",
                     "test": "compile", "status": "FAIL", "seconds": 0, "message": "compilation failed",
                     "log": log})
    wall = round(time.monotonic() - t0, 1)

    # With --test, cocotb reports the filtered-out tests as skipped; hide those.
    if a.test:
        rows = [r for r in rows if r["status"] != "NOT APPLICABLE"]
    counts = Counter(r["status"] for r in rows)
    by_suite = defaultdict(Counter)
    for r in rows:
        by_suite[r["suite"]][r["status"]] += 1
    result = {
        "generated_utc": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S"),
        "mode": "partial" if partial else "smoke" if a.smoke else "full",
        "git": git_state(), "tools": tool_versions(), "wall_seconds": wall,
        "random_cycles_per_test": cycles, "seeds": seeds,
        "configs": [f"w{w}_d{d}" for w, d in configs],
        "executed": counts["PASS"] + counts["FAIL"], "passed": counts["PASS"],
        "failed": counts["FAIL"], "not_applicable": counts["NOT APPLICABLE"],
        "by_suite": {k: dict(v) for k, v in by_suite.items()}, "tests": rows}

    dest = REPORTS if result["mode"] == "full" else BUILD / result["mode"]
    write_json(dest / "regression.json", result)
    write_csv(dest / "regression.csv", rows, COLUMNS)

    if jobs and not partial:
        fcov = merge_functional(jobs)
        # Gap analysis: what would each kind of stimulus have missed on its own?
        for key, module in (("missed_by_directed_alone", "test_fifo"),
                            ("missed_by_random_alone", "test_fifo_random")):
            for cfg, c in merge_functional([j for j in jobs if j.module == module]).items():
                fcov[cfg][key] = c["missed"]
        write_json(dest / "functional_coverage.json", fcov)
        ccov, sva_all = {}, Counter()
        for w, d in configs:
            files = [BUILD / "runs" / j.name / "coverage.dat" for j in jobs if (j.width, j.depth) == (w, d)]
            code, sva = code_coverage.merge([f for f in files if f.exists()])
            ccov[f"w{w}_d{d}"] = {"code": code_coverage.summarize(code), "assertion_triggers": dict(sva)}
            sva_all.update(sva)
        fails = Counter()
        for j in jobs:
            log = BUILD / "runs" / j.name / "sim.log"
            if log.exists():
                fails.update(re.findall(r"\[SVA-FAIL\] (AP_\w+)", log.read_text(errors="replace")))
        write_json(dest / "code_coverage.json", ccov)
        write_json(dest / "assertions.json", {
            "AP_" + k.removeprefix("CP_"): {"triggered": v, "failures": fails["AP_" + k.removeprefix("CP_")]}
            for k, v in sorted(sva_all.items())})
        unknown = set(fails) - {"AP_" + k.removeprefix("CP_") for k in sva_all}
        if unknown:        # a failure that cannot be attributed must not vanish from the report
            raise SystemExit(f"assertion failures with unknown names: {sorted(unknown)}")
        for cfg, c in fcov.items():
            cc = " ".join(f"{k}={v['percent']}%" for k, v in ccov[cfg]["code"].items())
            print(f"{cfg:9} functional={c['percent']}% ({c['hit']}/{c['total']})  code: {cc}")
            if c["missed"]:
                print("   uncovered:", ", ".join(c["missed"]))

    fail_rows = [r for r in rows if r["status"] == "FAIL"]
    if fail_rows and not partial:
        keep = dest / "failures"
        for r in fail_rows:
            src = ROOT / r["log"]
            if src.exists():
                keep.mkdir(parents=True, exist_ok=True)
                shutil.copy(src, keep / (r["suite"] + "_" + r["config"] + f"_s{r['seed']}.log"))
    for r in fail_rows[:20]:
        print(f"FAIL {r['suite']} {r['config']} seed={r['seed']} {r['test']}: {r['message']}")
        if r["suite"].startswith("test_"):
            print("     reproduce:", reproduce_command(r))
    for s, c in by_suite.items():
        print(f"{s:20} {dict(c)}")
    print(f"TOTAL executed={result['executed']} passed={result['passed']} failed={result['failed']} "
          f"not_applicable={result['not_applicable']} in {wall}s -> {dest.relative_to(ROOT)}/")
    if result["executed"] == 0:
        print("error: nothing was executed", file=sys.stderr)
        return 2
    return 1 if fail_rows else 0


if __name__ == "__main__":
    sys.exit(main())
