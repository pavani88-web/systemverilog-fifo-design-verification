#!/usr/bin/env python3
"""Simulate tb_waves with Icarus and draw timing diagrams from the VCD it writes.

Every level, value and transition in the pictures is read from the VCD; only the
caption text is written by hand. Also saves the VCDs and a GTKWave .gtkw file.
"""

import re
import sys

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

from fifo_sim import BUILD, ROOT, RTL, run

OUT = ROOT / "waveforms"
NAVY, INK, GRID, SHADE, BAD = "#1f3a5f", "#22272e", "#d5dae1", "#e8eef6", "#b3261e"
SIGNALS = ["clk", "rst_n", "wr_en", "wr_data", "rd_en", "rd_data", "rd_valid", "occupancy",
           "wr_ptr", "rd_ptr", "full", "empty", "overflow", "underflow"]


def read_vcd(path):
    """Return {signal: [(time_ps, value_string), ...]}, preferring the outer scope."""
    ids, waves, scope, t = {}, {}, [], 0
    for line in path.read_text().splitlines():
        tok = line.split()
        if not tok:
            continue
        if tok[0] == "$scope":
            scope.append(tok[2])
        elif tok[0] == "$upscope":
            scope.pop()
        elif tok[0] == "$var":
            name = tok[4].split("[")[0]
            if name in SIGNALS and name not in ids.values() and scope[-1] in ("tb_waves", "dut"):
                ids[tok[3]] = name
                waves[name] = []
        elif line[0] == "#":
            t = int(line[1:])
        elif line[0] == "b":
            if tok[1] in ids:
                waves[ids[tok[1]]].append((t, tok[0][1:]))
        elif line[0] in "01xzXZ" and line[1:] in ids:
            waves[ids[line[1:]]].append((t, line[0]))
    return waves, t


def text_of(v, name):
    if re.search("[xzXZ]", v):
        return "X"
    return f"{int(v, 2):02X}" if "data" in name else str(int(v, 2))


def draw(waves, end, path, title, notes, first=0, last=None, highlight=()):
    """notes: [(edge_number, text)]. Edge n is at 5 + 10 n ns."""
    last = last if last is not None else (end // 1000 - 5) // 10
    x0, x1 = first * 10, last * 10 + 10
    names = [s for s in SIGNALS if s in waves]
    fig, ax = plt.subplots(figsize=(max(9, 0.62 * (last - first + 2)), 0.42 * len(names) + 1.9))
    for e in range(first, last + 1):
        ax.axvline(5 + 10 * e, color=GRID, lw=0.8, zorder=0)
        ax.text(5 + 10 * e, 1.0, str(e), ha="center", va="bottom", fontsize=8, color=INK)
    ax.text(x0 - 1, 1.0, "clock edge", ha="right", va="bottom", fontsize=8, color=INK)
    for i, name in enumerate(names):
        base = -i
        colour = BAD if name in highlight else NAVY
        ax.text(x0 - 1, base + 0.3, name, ha="right", va="center", fontsize=9,
                family="monospace", color=INK)
        ev = waves[name] + [(end, waves[name][-1][1])]
        for (t, v), (t2, _) in zip(ev, ev[1:]):
            a, b = max(t / 1000, x0), min(t2 / 1000, x1)
            if b <= a:
                continue
            if name in ("wr_data", "rd_data", "occupancy", "wr_ptr", "rd_ptr"):
                ax.fill([a, a + .4, b - .4, b, b - .4, a + .4],
                        [base + .3, base + .62, base + .62, base + .3, base, base],
                        facecolor=SHADE, edgecolor=colour, lw=1)
                if b - a > 4:
                    ax.text((a + b) / 2, base + .3, text_of(v, name), ha="center", va="center",
                            fontsize=8, color=INK)
            else:
                y = base + (0.62 if v == "1" else 0.31 if v in "xzXZ" else 0)
                ax.plot([a, b], [y, y], color=colour, lw=1.4)
                if t2 / 1000 < x1 and t2 != end:
                    ax.plot([b, b], [base, base + .62], color=colour, lw=1.4)
    low = -len(names) + 0.35
    for k, (e, s) in enumerate(notes):
        y = low - 0.75 * (k % 3) - 0.35
        ax.plot([5 + 10 * e, 5 + 10 * e], [y + 0.18, 0.75], color="#b26a00", lw=0.9, ls=":", zorder=0)
        ax.text(5 + 10 * e, y, s, ha="center", va="center", fontsize=8, color=INK,
                bbox=dict(facecolor="white", edgecolor="#b26a00", lw=0.7, pad=2))
    ax.set_xlim(x0 - 14, x1 + 2)
    ax.set_ylim(low - 2.3, 1.9)
    ax.axis("off")
    ax.set_title(title, fontsize=11, color=INK, loc="left")
    fig.savefig(path, dpi=130, bbox_inches="tight", facecolor="white")
    plt.close(fig)


def simulate(rtl, name):
    exe, vcd = BUILD / f"{name}.vvp", OUT / f"{name}.vcd"
    for cmd in (["iverilog", "-g2012", "-o", exe, rtl, ROOT / "tb" / "tb_waves.sv"],
                ["vvp", "-n", exe, f"+VCD={vcd}"]):
        r = run(cmd)
        if r.returncode:
            sys.exit(r.stdout + r.stderr)
    # Drop the date so an unchanged design gives an unchanged file.
    vcd.write_text(re.sub(r"\$date.*?\$end\n", "", vcd.read_text(), count=1, flags=re.S))
    return read_vcd(vcd)


def main():
    OUT.mkdir(exist_ok=True)
    BUILD.mkdir(exist_ok=True)
    w, end = simulate(RTL, "baseline")
    draw(w, end, OUT / "overview.png", "sync_fifo, DEPTH = 4 (from waveforms/baseline.vcd)",
         [(1, "reset"), (2, "write A1"), (3, "read: A1 after edge 3"), (4, "underflow"), (7, "wr_ptr wraps"), (8, "full"),
          (9, "overflow: EE dropped"), (10, "both at full:\nread only"), (11, "both accepted"),
          (12, "rd_ptr wraps"), (15, "both at empty:\nwrite only"), (17, "idle")])
    draw(w, end, OUT / "read_latency.png", "Write, read and underflow: registered read, one-edge latency",
         [(2, "A1 stored"), (3, "rd_en sampled, rd_data = A1 right after"), (4, "FIFO empty: underflow, data held")],
         first=1, last=5)
    draw(w, end, OUT / "full_boundary.png", "Full boundary: overflow, then read and write together",
         [(8, "4th write: full"), (9, "EE rejected"), (10, "read B1, reject EF"), (11, "read B2, write C1")],
         first=7, last=12)
    bad, end2 = simulate(ROOT / "mutations" / "variants" / "M09_no_overflow_protect.sv", "fault_M09")
    draw(bad, end2, OUT / "fault_M09.png",
         "Injected fault M09 (no overflow protection): same stimulus, wrong result",
         [(8, "full, 4 entries"), (9, "EE accepted: occupancy 5,\nfull drops, B1 overwritten"),
          (10, "EE read instead of B1")], first=7, last=12, highlight=("occupancy", "full", "rd_data"))
    sigs = "\n".join(f"tb_waves.{s}" + {"wr_data": "[7:0]", "rd_data": "[7:0]", "occupancy": "[2:0]"}.get(s, "")
                     if s not in ("wr_ptr", "rd_ptr") else f"tb_waves.dut.{s}[1:0]" for s in SIGNALS)
    (OUT / "fifo.gtkw").write_text(f"[timestart] 0\n[size] 1500 620\n[pos] 0 0\n*-14.000000 0\n@22\n{sigs}\n")
    print("wrote", ", ".join(sorted(p.name for p in OUT.iterdir())))


if __name__ == "__main__":
    main()
