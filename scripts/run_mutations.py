#!/usr/bin/env python3
"""Mutation testing: does the verification environment catch real RTL defects?

Each mutant is compiled and run through the directed suite and one short random
suite in three configurations. Results are classified as:
  DETECTED       at least one test failed
  SURVIVED       compiled and every test passed
  COMPILE_ERROR  never simulated; excluded from the detection rate
Exit status is nonzero if a real defect survives, a mutant fails to compile, an
'equivalent' mutant is flagged, or the unmodified RTL does not pass.
"""

import argparse
import os
import re
import shutil
import sys
from collections import Counter
from concurrent.futures import ProcessPoolExecutor

from fifo_sim import BUILD, REPORTS, ROOT, RTL, Job, build, git_state, simulate, write_csv, write_json

sys.path.insert(0, str(ROOT / "mutations"))
from mutants import MUTANTS  # noqa: E402

CONFIGS = [(8, 16), (8, 5), (8, 1)]
VARIANTS = ROOT / "mutations" / "variants"
LOGS = REPORTS / "mutation_logs"


def make_variant(m):
    text = RTL.read_text()
    if text.count(m.old) != 1:
        raise SystemExit(f"{m.id}: pattern occurs {text.count(m.old)} times in the RTL; update mutants.py")
    text = text.replace(m.old, m.new)
    if "rd_valid_q" in m.new:
        text = text.replace("  logic rd_accept;\n", "  logic rd_accept;\n  logic rd_valid_q;\n", 1)
    header = (f"// *** INTENTIONALLY FAULTY RTL - DO NOT USE ***\n// Mutant {m.id}: {m.defect}\n"
              f"// Generated from rtl/sync_fifo.sv by scripts/run_mutations.py\n")
    path = VARIANTS / f"{m.id}.sv"
    path.write_text(header + text)
    return path


def experiment(args):
    mid, path, (w, d) = args
    base = BUILD / "mutants" / f"{mid}_w{w}_d{d}"
    ok, log = build(w, d, base / "obj", rtl=path)
    if not ok:
        return mid, (w, d), None, log.read_text(errors="replace")[-2000:] if log.exists() else ""
    rows, text = [], ""
    for module, cycles in (("test_fifo", None), ("test_fifo_random", 1000)):
        job = Job(w, d, module, 1)
        rows += simulate(job, base / "obj", base / module, cycles=cycles)
        sim = base / module / "sim.log"
        text += sim.read_text(errors="replace") if sim.exists() else ""
    return mid, (w, d), rows, text


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("--only", help="regular expression on mutant ids (results go to build/)")
    ap.add_argument("--jobs", type=int, default=os.cpu_count())
    a = ap.parse_args()
    before = RTL.read_bytes()
    VARIANTS.mkdir(exist_ok=True)
    chosen = [m for m in MUTANTS if not a.only or re.search(a.only, m.id)]
    if not chosen:
        raise SystemExit("no mutant matches --only")
    work = [("BASELINE", RTL, c) for c in CONFIGS]
    work += [(m.id, make_variant(m), c) for m in chosen for c in CONFIGS]
    logs = LOGS if not a.only else BUILD / "mutation_logs"
    if logs.exists():
        shutil.rmtree(logs)
    logs.mkdir(parents=True)

    raw = {}
    with ProcessPoolExecutor(a.jobs) as ex:
        for mid, cfg, rows, text in ex.map(experiment, work):
            raw.setdefault(mid, {})[cfg] = (rows, text)
    assert RTL.read_bytes() == before, "baseline RTL changed during mutation testing"

    def digest(mid):
        configs = {}
        for (w, d), (rows, text) in raw[mid].items():
            if rows is None:
                configs[f"w{w}_d{d}"] = {"status": "COMPILE_ERROR", "error": text}
                continue
            failed = [r for r in rows if r["status"] == "FAIL"]
            configs[f"w{w}_d{d}"] = {
                "status": "DETECTED" if failed else "SURVIVED",
                "tests_run": sum(r["status"] != "NOT APPLICABLE" for r in rows),
                "tests_failed": len(failed),
                "directed_failed": [r["test"] for r in failed if r["suite"] == "test_fifo"],
                "random_failed": [r["test"] for r in failed if r["suite"] == "test_fifo_random"],
                "first_message": failed[0]["message"] if failed else "",
                "scoreboard_checks": sorted(set(re.findall(r"\[SCOREBOARD-FAIL\].*?check=(\w+)", text))),
                "assertions": [k for k, _ in Counter(re.findall(r"\[SVA-FAIL\] (AP_\w+)", text)).most_common()]}
        return configs

    results = []
    for m in chosen:
        cfgs = digest(m.id)
        st = {c["status"] for c in cfgs.values()}
        status = "COMPILE_ERROR" if "COMPILE_ERROR" in st else "DETECTED" if "DETECTED" in st else "SURVIVED"
        lines = [f"{m.id}: {m.defect}", f"Root cause: {m.root_cause}", ""]
        for cfg, (rows, text) in raw[m.id].items():
            ev = [x.strip() for x in text.splitlines() if "-FAIL]" in x]
            lines += [f"== w{cfg[0]}_d{cfg[1]}: {len(ev)} logged failure lines, first 12:"] + ev[:12] + [""]
        (logs / f"{m.id}.log").write_text("\n".join(lines))
        results.append({"id": m.id, "category": m.category, "defect": m.defect, "root_cause": m.root_cause,
                        "change": {"old": m.old, "new": m.new}, "expect": m.expect, "status": status,
                        "detected_in": [k for k, v in cfgs.items() if v["status"] == "DETECTED"],
                        "configs": cfgs})
        print(f"{m.id:26} {status:13} in {','.join(results[-1]['detected_in']) or '-'}")

    base = digest("BASELINE")
    base_ok = all(v["status"] == "SURVIVED" for v in base.values())
    real = [r for r in results if r["expect"] == "detected" and r["status"] != "COMPILE_ERROR"]
    caught = [r for r in real if r["status"] == "DETECTED"]

    def by(pred):
        return sum(any(pred(c) for c in r["configs"].values()) for r in real)
    summary = {
        "git": git_state(), "configs": [f"w{w}_d{d}" for w, d in CONFIGS], "baseline_passes": base_ok,
        "valid_defects": len(real), "detected": len(caught),
        "detection_rate_percent": round(100 * len(caught) / len(real), 1) if real else None,
        "compile_errors": sum(r["status"] == "COMPILE_ERROR" for r in results),
        "caught_by_directed_tests": by(lambda c: c.get("directed_failed")),
        "caught_by_random_tests": by(lambda c: c.get("random_failed")),
        "caught_by_scoreboard": by(lambda c: c.get("scoreboard_checks")),
        "caught_by_assertions": by(lambda c: c.get("assertions")),
        "mutants": results}
    dest = REPORTS if not a.only else BUILD
    write_json(dest / "mutation.json", summary)
    write_csv(dest / "mutation.csv",
              [dict(r, detected_in=" ".join(r["detected_in"])) for r in results],
              ["id", "category", "defect", "expect", "status", "detected_in", "root_cause"])
    print({k: v for k, v in summary.items() if k not in ("mutants", "git")})
    bad = (not base_ok or summary["compile_errors"] or len(caught) != len(real)
           or any(r["status"] == "DETECTED" for r in results if r["expect"] == "equivalent"))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
