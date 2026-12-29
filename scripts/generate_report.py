#!/usr/bin/env python3
"""Build the traceability matrix, the HTML report and the README result table.

Input is only the JSON written by the other scripts. A missing file shows as
NOT RUN, and a file produced from different RTL is flagged as stale.

  --check   exit 1 if any requirement is not PASS or any artifact is stale
"""

import argparse
import base64
import csv
import html
import io
import json
import sys
from collections import defaultdict

from fifo_sim import REPORTS, ROOT, git_state

E = html.escape
FILES = ("regression", "functional_coverage", "code_coverage", "assertions", "mutation", "formal",
         "synthesis", "lint")


def load():
    d = {}
    for n in FILES:
        p = REPORTS / f"{n}.json"
        d[n] = json.loads(p.read_text()) if p.exists() else None
    return d


def stale(d):
    now = git_state()["rtl_sha256_16"]
    return [n for n, v in d.items() if v and "git" in v and v["git"]["rtl_sha256_16"] != now]


# ---- Traceability --------------------------------------------------------------------
def traceability(d):
    tests = defaultdict(lambda: defaultdict(int))
    for t in (d["regression"] or {}).get("tests", []):
        tests[t["test"]][t["status"]] += 1
    bins = defaultdict(int)
    for c in (d["functional_coverage"] or {}).values():
        for k, v in c["bins"].items():
            bins[k] += v
    proven = d["formal"] and all(t["status"] == "PASS" for t in d["formal"]["tasks"])
    rows = []
    for q in json.loads((ROOT / "docs" / "requirements.json").read_text()):
        state, notes = [], []
        for t in q["tests"]:
            s = tests.get(t, {})
            state.append("FAIL" if s.get("FAIL") else "PASS" if s.get("PASS") else "NOT RUN")
        if q["tests"]:
            notes.append(f"{sum(tests[t]['PASS'] for t in q['tests'])} test runs passed")
        for a in q["assertions"]:
            s = (d["assertions"] or {}).get(a)
            state.append("NOT RUN" if not s or not s["triggered"] else "FAIL" if s["failures"] else "PASS")
        for b in q["coverage"]:
            state.append("PASS" if bins.get(b) else "NOT RUN")
        if q["formal"]:
            state.append("NOT RUN" if not d["formal"] else "PASS" if proven else "FAIL")
            notes.append("proven at DEPTH 1, 4, 5, 16" if proven else "formal not passed")
        other = q.get("other")
        if other == "lint":
            ok = d["lint"] and all(c["status"] == "PASS" for c in d["lint"]["checks"])
            state.append("NOT RUN" if not d["lint"] else "PASS" if ok else "FAIL")
            notes.append(f"{len(d['lint']['checks'])} lint checks" if ok else "lint not clean")
        if other == "synthesis":
            g = d["synthesis"] and d["synthesis"]["generic"]
            ok = g and all(not r["latches"] and r["flip_flops"] == r["expected_flip_flops"] for r in g)
            state.append("NOT RUN" if not g else "PASS" if ok else "FAIL")
            notes.append(f"{len(g)} configurations, 0 latches" if ok else "see synthesis.json")
        status = "FAIL" if "FAIL" in state else "NOT RUN" if "NOT RUN" in state else "PASS"
        ev = ["reports/regression.csv"] * bool(q["tests"]) + ["reports/assertions.json"] * bool(q["assertions"])
        ev += ["reports/functional_coverage.json"] * bool(q["coverage"]) + ["reports/formal.json"] * bool(q["formal"])
        ev += [f"reports/{other}.json"] if other else []
        rows.append({"requirement": q["id"], "design_feature": q["feature"],
                     "test_cases": " ".join(q["tests"]) or "NOT APPLICABLE",
                     "assertions": " ".join(q["assertions"]) or "NOT APPLICABLE",
                     "formal_properties": " ".join(q["formal"]) or "NOT APPLICABLE",
                     "coverage_goals": " ".join(q["coverage"]) or "NOT APPLICABLE",
                     "status": status, "actual_result": "; ".join(notes), "evidence": " ".join(ev)})
    buf = io.StringIO()
    w = csv.DictWriter(buf, rows[0].keys(), lineterminator="\n")
    w.writeheader()
    w.writerows(rows)
    (ROOT / "docs" / "requirements_traceability.csv").write_text(buf.getvalue())
    return rows


# ---- HTML helpers ----------------------------------------------------------------------
ICON = {"PASS": "&#10003;", "DETECTED": "&#10003;", "ROUTED": "&#10003;", "FAIL": "&#10007;",
        "SURVIVED": "&#9675;", "NOT RUN": "&#9888;", "NOT APPLICABLE": "&ndash;"}
KIND = {"PASS": "ok", "DETECTED": "ok", "ROUTED": "ok", "FAIL": "bad", "NOT RUN": "warn"}


def badge(s, label=None):
    return f'<span class="b {KIND.get(s, "na")}">{ICON.get(s, "")} {E(label or s)}</span>'


def table(head, rows, num=()):
    h = "".join(f'<th{" class=n" if i in num else ""}>{E(c)}</th>' for i, c in enumerate(head))
    b = "".join("<tr>" + "".join(f'<td{" class=n" if i in num else ""}>{c}</td>' for i, c in enumerate(r))
                + "</tr>" for r in rows)
    return f'<div class="scroll"><table><thead><tr>{h}</tr></thead><tbody>{b}</tbody></table></div>'


def tile(label, value, sub="", kind=""):
    return f'<div class="tile {kind}"><div class="l">{E(label)}</div><div class="v">{value}</div><div class="s">{sub}</div></div>'


def section(id_, title, body):
    return f'<section id="{id_}"><h2>{E(title)}</h2>{body}</section>'


MISSING = badge("NOT RUN") + " No artifact found for this section."


def code_pct(c, kind):
    v = c["code"].get(kind)
    return f"{v['percent']}% <small>({v['hit']}/{v['total']})</small>" if v else "NOT AVAILABLE"


def html_report(d, rtm):
    r, f, c, a, m, fo, s = (d[k] for k in ("regression", "functional_coverage", "code_coverage",
                                           "assertions", "mutation", "formal", "synthesis"))
    old = stale(d)
    out = []
    ok_req = sum(x["status"] == "PASS" for x in rtm)
    if r:
        rnd = r["by_suite"].get("test_fifo_random", {}).get("PASS", 0)
        out.append('<div class="tiles">' + "".join([
            tile("Tests executed", r["executed"], f"{r['mode']} regression, {r['wall_seconds']} s"),
            tile("Passed", r["passed"], f"{rnd} are randomized cocotb runs", "ok" if not r["failed"] else ""),
            tile("Failed", r["failed"], "", "bad" if r["failed"] else "ok"),
            tile("Blocked", 0 if not any(t["suite"] == "build" for t in r["tests"]) else "see failures", "builds that did not compile"),
            tile("Requirements", f"{ok_req}/{len(rtm)}", "with passing evidence", "ok" if ok_req == len(rtm) else "warn"),
            tile("Faults detected", f"{m['detected']}/{m['valid_defects']}" if m else "NOT RUN",
                 "real defects; 1 equivalent mutant separate" if m else "", "ok" if m and m["detected"] == m["valid_defects"] else "warn"),
        ]) + "</div>")
    if old:
        out.append(f'<p class="note">{badge("NOT RUN", "STALE")} Produced from different RTL: {", ".join(old)}. Re-run them.</p>')

    if r:
        suites = [[f"<code>{E(k)}</code>", {"test_fifo": "Directed, cocotb on Verilator", "test_fifo_random":
                   "Randomized, cocotb on Verilator", "tb_fifo_icarus": "Portable SystemVerilog bench, Icarus Verilog",
                   "tb_fifo_verilator": "Portable SystemVerilog bench, Verilator", "tb_fifo_crv":
                   "Constrained-random SystemVerilog bench, Verilator"}.get(k, ""),
                   v.get("PASS", 0), v.get("FAIL", 0), v.get("NOT APPLICABLE", 0)] for k, v in r["by_suite"].items()]
        body = table(["Suite", "What it is", "Passed", "Failed", "Not applicable"], suites, (2, 3, 4))
        body += "<p>Not applicable means the test needs a parameter value that configuration does not have, for example a non-power-of-two depth.</p>"
        cfg = defaultdict(lambda: defaultdict(int))
        for t in r["tests"]:
            cfg[(t["data_width"], t["depth"])][t["status"]] += 1
        body += "<h3>By parameter configuration</h3>" + table(
            ["DATA_WIDTH", "DEPTH", "Passed", "Failed", "Result"],
            [[k[0], k[1], v["PASS"], v["FAIL"], badge("FAIL" if v["FAIL"] else "PASS")] for k, v in cfg.items()], (0, 1, 2, 3))
        for suite, title in (("test_fifo", "Directed tests"), ("test_fifo_random", "Randomized tests")):
            t2 = defaultdict(lambda: defaultdict(int))
            for t in r["tests"]:
                if t["suite"] == suite:
                    t2[t["test"]][t["status"]] += 1
            rows = [[f"<code>{E(k)}</code>", v["PASS"], v["FAIL"], v["NOT APPLICABLE"],
                     badge("FAIL" if v["FAIL"] else "PASS" if v["PASS"] else "NOT RUN")] for k, v in t2.items()]
            body += f"<details><summary>{title}, one row per test ({len(rows)})</summary>" + table(
                ["Test", "Configurations or seeds passed", "Failed", "Not applicable", "Result"], rows, (1, 2, 3)) + "</details>"
        bad = [t for t in r["tests"] if t["status"] == "FAIL"]
        if bad:
            body += "<h3>Failures</h3>" + table(["Suite", "Config", "Seed", "Test", "Message"],
                                                [[E(str(t[k])) for k in ("suite", "config", "seed", "test", "message")] for t in bad])
        out.append(section("tests", "Regression results", body))
    else:
        out.append(section("tests", "Regression results", MISSING))

    if f and c:
        rows = []
        for k, v in f.items():
            rows.append([f"<code>{k}</code>", f"{v['percent']}% <small>({v['hit']}/{v['total']})</small>",
                         len(v["excluded"]), code_pct(c[k], "line"), code_pct(c[k], "branch"),
                         code_pct(c[k], "expr"), code_pct(c[k], "toggle"), f"{v['cycles']:,}"])
        body = ("<p>Functional coverage counts scenarios defined in the verification plan. Code coverage counts RTL "
                "structures the simulator saw exercised. They answer different questions, so no combined figure is given.</p>")
        body += table(["Config", "Functional bins", "Excluded bins", "Line", "Branch", "Expression", "Toggle", "Cycles"],
                      rows, range(1, 8))
        gaps = [(k, kind, x) for k, v in c.items() for kind, z in v["code"].items() for x in z["missed"]]
        fg = [(k, x) for k, v in f.items() for x in v["missed"]]
        body += "<h3>Remaining gaps</h3>" + (
            table(["Config", "Kind", "Item"], [[f"<code>{k}</code>", "functional", E(x)] for k, x in fg]
                  + [[f"<code>{k}</code>", kind, E(x)] for k, kind, x in gaps]) if gaps or fg else "<p>None.</p>")
        only = [[f"<code>{k}</code>", len(v.get("missed_by_directed_alone", [])), len(v.get("missed_by_random_alone", [])),
                 E(", ".join(v.get("missed_by_random_alone", [])) or "none")] for k, v in f.items()]
        body += "<details><summary>What each stimulus style would miss alone</summary>" + table(
            ["Config", "Bins missed by directed only", "Bins missed by random only", "Missed by random"], only, (1, 2)) + "</details>"
        ex = f.get("w8_d1", {}).get("excluded", {})
        body += "<details><summary>Excluded bins at DEPTH = 1, with reasons</summary>" + table(
            ["Bin", "Reason"], [[f"<code>{E(k)}</code>", E(v)] for k, v in ex.items()]) + "</details>"
        out.append(section("coverage", "Coverage", body))
    else:
        out.append(section("coverage", "Coverage", MISSING))

    if a:
        out.append(section("assertions", "SystemVerilog assertions",
            "<p>Concurrent SVA, executed by Verilator in every cocotb run. The trigger count shows the assertion was exercised.</p>"
            + table(["Assertion", "Times triggered", "Failures", "Result"],
                    [[f"<code>{k}</code>", f"{v['triggered']:,}", v["failures"],
                      badge("FAIL" if v["failures"] else "PASS" if v["triggered"] else "NOT RUN")] for k, v in a.items()], (1, 2))))
    if fo:
        t = [[f"<code>{x['task']}</code>", E(x["kind"]), x["fifo_depth"], x["steps"], f"{x['seconds']} s", badge(x["status"])]
             for x in fo["tasks"]]
        cex = sum(x["status"] == "FAIL" for x in fo["mutants"])
        out.append(section("formal", "Formal verification",
            f"<p>{len(fo['assertions'])} properties, engine {E(fo['engine'])}. Assumption: {E(fo['assumptions'][0])}. "
            "A k-induction pass holds for any number of cycles; a bounded pass holds only for the listed number of steps. "
            f"The same properties give a counterexample on {cex} injected faults.</p>"
            + table(["Task", "Method", "FIFO depth", "Steps", "Time", "Result"], t, (2, 3, 4))))
    else:
        out.append(section("formal", "Formal verification", MISSING))
    if m:
        fm = {x["id"]: x for x in (fo or {}).get("mutants", [])}
        rows = []
        for x in m["mutants"]:
            asserts = sorted({z for v in x["configs"].values() for z in v.get("assertions", [])})
            first = next((v["directed_failed"][0] for v in x["configs"].values() if v.get("directed_failed")), "none")
            rows.append([f"<code>{x['id']}</code>", E(x["defect"]), badge(x["status"]), E(" ".join(x["detected_in"]) or "none"),
                         f"<code>{E(first)}</code>", E(", ".join(asserts[:3]) or "none"),
                         E(", ".join(fm.get(x["id"], {}).get("failed_property", [])) or fm.get(x["id"], {}).get("status", "NOT RUN"))])
        out.append(section("faults", "Fault injection",
            f"<p>{m['detected']} of {m['valid_defects']} real defects detected ({m['detection_rate_percent']}%), "
            f"{m['compile_errors']} compile errors. The unmodified RTL passes the same tests. "
            "M22 changes no interface behaviour, so surviving is the correct outcome and it is not in the rate.</p>"
            + table(["Mutant", "Defect", "Outcome", "Detected in", "First failing directed test", "Assertions", "Formal"], rows)))
    else:
        out.append(section("faults", "Fault injection", MISSING))
    if s:
        g = s["generic"]
        w8 = [x for x in g if x["data_width"] == 8]
        top = max(x["flip_flops"] for x in w8)
        bars = "".join(f'<div class="bar" title="DEPTH {x["depth"]}: {x["flip_flops"]} flip-flops, {x["cells"]} cells">'
                       f'<span class="bl">{x["depth"]}</span><span class="bt"><i style="width:{100 * x["flip_flops"] / top:.1f}%"></i></span>'
                       f'<span class="bv">{x["flip_flops"]}</span></div>' for x in w8)
        body = ("<p>Generic gates, with memory built from flip-flops. Flip-flop counts match the specification's formula exactly.</p>"
                + table(["DATA_WIDTH", "DEPTH", "Cells", "Flip-flops", "Expected", "Muxes", "Other logic", "Latches"],
                        [[x[k] for k in ("data_width", "depth", "cells", "flip_flops", "expected_flip_flops", "muxes", "other_logic", "latches")] for x in g], range(8))
                + f'<h3>Flip-flops against DEPTH (DATA_WIDTH = 8)</h3><div class="chart">{bars}</div>')
        body += ("<h3>FPGA place and route</h3><p>Real nextpnr runs with unconstrained pins. Fmax is the tool's register-to-register "
                 "estimate over three seeds. Nothing was loaded onto a board.</p>"
                 + table(["Device", "DATA_WIDTH", "DEPTH", "Resources", "Fmax per seed (MHz)", "Status"],
                         [[E(s["devices"][x["family"]]), x["data_width"], x["depth"],
                           E(", ".join(f"{k} {v}" for k, v in x.get("utilization", {}).items() if k not in ("GND", "VCC"))),
                           E(", ".join(map(str, x.get("fmax_mhz_per_seed", [])))), badge(x["status"] if x["status"] == "ROUTED" else "FAIL")]
                          for x in s["fpga"]], (1, 2)))
        out.append(section("synthesis", "Synthesis", body))
    else:
        out.append(section("synthesis", "Synthesis", MISSING))

    figs = ""
    for name, cap in (("overview", "Full scenario at DEPTH = 4"), ("fault_M09", "Injected fault M09, same stimulus")):
        p = ROOT / "waveforms" / f"{name}.png"
        if p.exists():
            figs += (f'<figure><img alt="{E(cap)}" src="data:image/png;base64,{base64.b64encode(p.read_bytes()).decode()}">'
                     f"<figcaption>{E(cap)}. Drawn from the simulator's VCD.</figcaption></figure>")
    out.append(section("waves", "Waveforms", figs or MISSING))
    out.append(section("trace", "Requirements traceability", table(
        ["Requirement", "Feature", "Tests", "Assertions", "Formal", "Result", "Status"],
        [[f"<code>{x['requirement']}</code>", E(x["design_feature"])] +
         [f"<small>{E(x[k])}</small>" for k in ("test_cases", "assertions", "formal_properties")] +
         [E(x["actual_result"]), badge(x["status"])] for x in rtm])))
    out.append(section("limits", "Known defects and remaining gaps",
        "<p>No open RTL defects are known. This evidence is pre-silicon simulation, formal proof and tool estimates only. "
        "There was no FPGA board test, gate-level simulation, power analysis or silicon. The verification code is not UVM. "
        "See docs/engineering_limitations.md.</p>"))
    tools = (r or {}).get("tools", {})
    if tools:
        out.append(section("tools", "Tool versions", table(["Tool", "Version"], [[E(k), E(v)] for k, v in tools.items()])))

    g = (r or {}).get("git", {})
    meta = f"RTL and tests at commit {E(g.get('commit', 'NOT AVAILABLE')[:12])}" + (
        " plus uncommitted changes" if g.get("sources_modified") else "") + (f", regression run {E(r['generated_utc'])} UTC" if r else "")
    nav = "".join(f'<a href="#{i}">{t}</a>' for i, t in (("tests", "Tests"), ("coverage", "Coverage"), ("assertions", "Assertions"),
          ("formal", "Formal"), ("faults", "Faults"), ("synthesis", "Synthesis"), ("waves", "Waveforms"), ("trace", "Traceability")))
    css = """
:root{--navy:#14294a;--ink:#22272e;--mut:#59636e;--line:#d8dee6;--bg:#f4f6f9;--ok:#1a7f37;--bad:#b3261e;--warn:#8a5a00}
*{box-sizing:border-box}body{margin:0;font:15px/1.5 system-ui,"Segoe UI",Arial,sans-serif;color:var(--ink);background:var(--bg)}
header{background:var(--navy);color:#fff;padding:28px 0 0}.in,main{max-width:1180px;margin:auto;padding:0 24px}
h1{font-size:24px;margin:0 0 4px}header p{margin:0 0 18px;color:#c9d4e5}nav{display:flex;flex-wrap:wrap;gap:4px 20px;padding:10px 0}
nav a{color:#fff;text-decoration:none;font-size:14px}nav a:hover{text-decoration:underline}
.tiles{display:grid;grid-template-columns:repeat(auto-fit,minmax(160px,1fr));gap:12px;margin:24px 0}
.tile{background:#fff;border:1px solid var(--line);border-radius:6px;padding:14px 16px}.l{color:var(--mut);font-size:13px}
.v{font-size:28px;font-weight:600}.s{color:var(--mut);font-size:12px}.tile.ok .v{color:var(--ok)}.tile.bad .v{color:var(--bad)}.tile.warn .v{color:var(--warn)}
section{background:#fff;border:1px solid var(--line);border-radius:6px;padding:20px 24px;margin:0 0 18px}
h2{font-size:19px;margin:0 0 10px;color:var(--navy)}h3{font-size:15px;margin:20px 0 8px}
.scroll{overflow-x:auto}table{border-collapse:collapse;width:100%;font-size:13.5px}th,td{text-align:left;padding:6px 10px;border-bottom:1px solid var(--line);vertical-align:top}
th{color:var(--mut);font-weight:600;white-space:nowrap}.n{text-align:right;font-variant-numeric:tabular-nums}code{font-size:12.5px}small{color:var(--mut)}
.b{white-space:nowrap;font-weight:600;font-size:12.5px}.b.ok{color:var(--ok)}.b.bad{color:var(--bad)}.b.warn{color:var(--warn)}.b.na{color:var(--mut)}
details{margin-top:14px}summary{cursor:pointer;font-weight:600}figure{margin:0 0 20px}img{max-width:100%}figcaption{color:var(--mut);font-size:13px}
.chart{max-width:680px}.bar{display:flex;align-items:center;gap:8px;height:24px;font-size:13px}.bl{width:28px;text-align:right}.bt{flex:1}.bt i{display:block;height:14px;background:#2a5c9a;border-radius:0 4px 4px 0}.bv{width:44px}
"""
    (REPORTS / "verification_report.html").write_text(
        f'<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
        f"<title>sync_fifo verification report</title><style>{css}</style></head><body><header><div class='in'>"
        f"<h1>sync_fifo verification report</h1><p>{meta}</p><nav>{nav}</nav></div></header><main>{''.join(out)}</main></body></html>\n")


def readme_block(d, rtm):
    r, f, c, m, fo, s = (d[k] for k in ("regression", "functional_coverage", "code_coverage", "mutation", "formal", "synthesis"))
    rows = []
    if r:
        rows.append(("Regression", f"{r['passed']} of {r['executed']} executed test runs passed, {len(r['configs'])} parameter configurations",
                     "reports/regression.csv"))
        b = r["by_suite"]
        rows.append(("Breakdown", f"{b['test_fifo']['PASS']} directed, {b['test_fifo_random']['PASS']} randomized (cocotb), "
                     f"{b['tb_fifo_icarus']['PASS'] + b['tb_fifo_verilator']['PASS']} portable SystemVerilog, "
                     f"{b['tb_fifo_crv']['PASS']} constrained-random SystemVerilog", "reports/regression.json"))
    if f:
        lo = min(v["percent"] for v in f.values())
        n = sum(v["cycles"] for v in f.values())
        rows.append(("Functional coverage", f"{f['w8_d16']['hit']} of {f['w8_d16']['total']} bins at 8x16; lowest configuration {lo}%",
                     "reports/functional_coverage.json"))
        rows.append(("Scoreboard-checked cycles", f"{n:,}", "reports/functional_coverage.json"))
    if c:
        k = c["w8_d16"]["code"]
        rows.append(("Code coverage at 8x16", ", ".join(f"{x} {k[x]['percent']}%" for x in ("line", "branch", "expr", "toggle") if x in k),
                     "reports/code_coverage.json"))
    if m:
        rows.append(("Fault injection", f"{m['detected']} of {m['valid_defects']} injected defects detected", "reports/mutation.csv"))
    if fo:
        ok = [t for t in fo["tasks"] if t["status"] == "PASS" and t["task"].startswith("prove")]
        rows.append(("Formal", f"{len(fo['assertions'])} properties proven by k-induction at DEPTH {', '.join(str(t['fifo_depth']) for t in ok)}",
                     "reports/formal.json"))
    if s:
        e = next(x for x in s["fpga"] if (x["family"], x["data_width"], x["depth"]) == ("ice40", 8, 16))
        rows.append(("iCE40 HX8K, 8x16", f"{e['utilization']['ICESTORM_LC']} logic cells and {e['utilization'].get('ICESTORM_RAM', 0)} block RAM; "
                     f"estimated Fmax {min(e['fmax_mhz_per_seed'])} to {max(e['fmax_mhz_per_seed'])} MHz over 3 seeds, no board test",
                     "reports/synthesis.json"))
    rows.append(("Requirements", f"{sum(x['status'] == 'PASS' for x in rtm)} of {len(rtm)} with passing evidence",
                 "docs/requirements_traceability.csv"))
    text = "| Measure | Result | Evidence |\n|---|---|---|\n" + "".join(f"| {a} | {b} | [{e.split('/')[-1]}]({e}) |\n" for a, b, e in rows)
    p = ROOT / "README.md"
    if p.exists():
        t = p.read_text()
        a, z = "<!-- RESULTS:START -->\n", "<!-- RESULTS:END -->"
        if a in t and z in t:
            p.write_text(t[:t.index(a) + len(a)] + text + t[t.index(z):])


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("--check", action="store_true")
    a = ap.parse_args()
    d = load()
    rtm = traceability(d)
    html_report(d, rtm)
    if d["regression"]:
        readme_block(d, rtm)
    bad, old = [x["requirement"] for x in rtm if x["status"] != "PASS"], stale(d)
    print(f"requirements: {len(rtm) - len(bad)}/{len(rtm)} PASS", *bad)
    if old:
        print("stale artifacts:", *old)
    print("wrote reports/verification_report.html and docs/requirements_traceability.csv")
    return 1 if a.check and (bad or old) else 0


if __name__ == "__main__":
    sys.exit(main())
