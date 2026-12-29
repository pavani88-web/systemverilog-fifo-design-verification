#!/usr/bin/env python3
"""Formal verification with SymbiYosys.

1. Runs every task of formal/fifo.sby on the real RTL (all must pass).
2. Runs the same properties on every mutant as bounded model checking at
   DEPTH=5. Real defects must produce a counterexample and the equivalent mutant
   must not. This shows the properties are really connected to the design.
"""

import re
import shutil
import sys
import time
from concurrent.futures import ProcessPoolExecutor

from fifo_sim import BUILD, REPORTS, ROOT, git_state, run, tool_versions, write_json

sys.path.insert(0, str(ROOT / "mutations"))
from mutants import MUTANTS  # noqa: E402

SBY = ROOT / "formal" / "fifo.sby"
KINDS = {"prove": "unbounded proof (k-induction)", "bmc": "bounded model check", "cover": "reachability"}
# Edge-triggered asynchronous reset is outside this single-clock formal model.
NOT_APPLICABLE = {"M15_async_reset": "asynchronous reset cannot be expressed in the single-clock model"}


def sby(args):
    label, cfg, task = args
    out = BUILD / "formal" / label
    if out.exists():
        shutil.rmtree(out)
    t = time.monotonic()
    r = run(["sby", "-f", "-d", out, cfg, task], cwd=ROOT)
    text = r.stdout + r.stderr
    m = re.search(r"DONE \((\w+)", text)
    full = out / "PASS"                       # the console summary lists only the first few covers
    text += full.read_text() if full.exists() else ""
    return {"task": task, "label": label, "status": m.group(1) if m else "ERROR",
            "seconds": round(time.monotonic() - t, 2),
            "failed_property": sorted(set(re.findall(r"failed assertion fifo_formal\.(\w+)", text))),
            "covers_reached": sorted(set(re.findall(r"reached cover statement fifo_formal\.(\w+)", text))),
            "tail": "" if m and m.group(1) in ("PASS", "FAIL") else text[-1200:]}


def main():
    text = SBY.read_text()
    tasks = re.findall(r"^((?:prove|bmc|cover)_d\d+)\s", text.split("[options]")[0], re.M)
    depth = {k: int(d) for k, d in re.findall(r"^(prove|bmc|cover):\s+depth (\d+)", text, re.M)}
    cfgdir = BUILD / "formal_cfg"
    cfgdir.mkdir(parents=True, exist_ok=True)
    jobs = [(t, SBY, t) for t in tasks]
    for m in MUTANTS:
        if m.id in NOT_APPLICABLE:
            continue
        cfg = cfgdir / f"{m.id}.sby"
        cfg.write_text(text.replace("\nrtl/sync_fifo.sv\n", f"\nsync_fifo.sv mutations/variants/{m.id}.sv\n"))
        jobs.append((m.id, cfg, "bmc_d5"))
    with ProcessPoolExecutor() as ex:
        done = {r["label"]: r for r in ex.map(sby, jobs)}

    base = []
    for t in tasks:
        r = done[t]
        kind = t.split("_")[0]
        base.append(dict(r, kind=KINDS[kind], steps=depth[kind], fifo_depth=int(t.split("_d")[1])))
        print(f"{t:10} {r['status']:6} {KINDS[kind]}, {depth[kind]} steps, {r['seconds']}s "
              f"{' '.join(r['covers_reached'])}")
    muts, ok = [], all(b["status"] == "PASS" for b in base)
    declared = set(re.findall(r"\b(c_\w+)\s*:\s*cover", (ROOT / "formal" / "fifo_formal.sv").read_text()))
    for b in base:
        if b["task"].startswith("cover"):
            b["covers_missed"] = sorted(declared - set(b["covers_reached"]))
            ok &= not b["covers_missed"]
    for m in MUTANTS:
        if m.id in NOT_APPLICABLE:
            muts.append({"id": m.id, "status": "NOT APPLICABLE", "note": NOT_APPLICABLE[m.id]})
            continue
        r = done[m.id]
        want = "PASS" if m.expect == "equivalent" else "FAIL"
        ok &= r["status"] == want
        muts.append({"id": m.id, "status": r["status"], "expected": want, "seconds": r["seconds"],
                     "failed_property": r["failed_property"], "tail": r["tail"]})
        print(f"{m.id:26} {r['status']:6} (expected {want}) {' '.join(r['failed_property'])}")
    src = (ROOT / "formal" / "fifo_formal.sv").read_text()
    props = re.findall(r"\b([ah]_\w+)\s*:\s*assert", src)
    write_json(REPORTS / "formal.json", {
        "git": git_state(), "sby": tool_versions()["sby"], "engine": "smtbmc boolector",
        "assumptions": ["rst_n is low in the first cycle; all other inputs are unconstrained"],
        "assertions": props, "tasks": base, "mutants": muts, "all_as_expected": ok})
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
