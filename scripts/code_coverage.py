"""Read Verilator coverage.dat files and summarize them.

A 'point' is one line block, branch arm, expression term or signal-bit toggle in
rtl/sync_fifo.sv. Kinds are never added together into one percentage.
"""

import re
from collections import defaultdict

_REC = re.compile(r"^C '(.*)' (\d+)$")


def read(path):
    """Yield (fields, hits) for each record of one coverage.dat."""
    for line in path.read_text(errors="replace").splitlines():
        m = _REC.match(line)
        if m:
            fields = dict(p.split("\x02", 1) for p in m.group(1).split("\x01") if "\x02" in p)
            yield fields, int(m.group(2))


def merge(paths):
    """Sum hits per point over runs of the SAME build. Returns (code, assertions)."""
    code, sva = defaultdict(int), defaultdict(int)
    for p in paths:
        for f, hits in read(p):
            kind = f["page"].split("/")[0].removeprefix("v_")
            name = f["f"].rsplit("/", 1)[-1]
            # Verilator files branch arms (if/else/case) under its "line" page.
            if kind == "line" and f.get("o", "").split("_")[0] in ("if", "else", "elsif", "case"):
                kind = "branch"
            if name == "sync_fifo.sv" and kind in ("line", "branch", "toggle", "expr"):
                code[(kind, int(f["l"]), int(f["n"]), f.get("o", ""))] += hits
            elif name == "fifo_assertions.sv" and kind == "user":
                sva[f["h"].rsplit(".", 1)[-1]] += hits
    return code, sva


def summarize(code):
    out = {}
    for kind in ("line", "branch", "expr", "toggle"):
        pts = {k: v for k, v in code.items() if k[0] == kind}
        if pts:
            hit = sum(1 for v in pts.values() if v)
            out[kind] = {
                "hit": hit, "total": len(pts), "percent": round(100 * hit / len(pts), 2),
                "missed": [f"line {k[1]}: {k[3]}" for k, v in sorted(pts.items()) if not v][:40]}
    return out
