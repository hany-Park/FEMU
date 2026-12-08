#!/usr/bin/env python3
"""WAF over host writes, from the periodic STATS lines in femu.log.

usage: python3 plot_waf.py OUT.svg LABEL=path/to/femu.log [LABEL=...] [--window GIB]

Two panels on the same axes: cumulative WAF since power-on, and the WAF of
the last --window GiB of host writes (default 20). The x axis is host writes,
not time, so runs that wrote different amounts are compared at the same point.
Also writes OUT.csv with the plotted points (the table view of the chart).
No third-party packages: the SVG is written by hand.
"""
import re
import sys
from pathlib import Path

PAGE = 4096
GIB = 2**30 / PAGE                       # pages per GiB
KEY = re.compile(r"FTL-Log: (\w+)\s*:\s*([\d.]+)")

# reference palette (dataviz skill): categorical slots 1-5 (light, dark) in
# fixed order, and chart ink. Slots 3-5 sit below 3:1 on the light surface, so
# every series also gets a legend entry and a direct end label.
SERIES = [("#257de0", "#338ced"), ("#f47230", "#e76624"), ("#00b894", "#00a888"),
          ("#f2a600", "#d28e05"), ("#ee7fac", "#e24d8b")]
LIGHT = dict(surface="#fcfcfb", ink="#0b0b0b", ink2="#52514e", muted="#898781",
             grid="#e1e0d9", axis="#c3c2b7")
DARK = dict(surface="#1a1a19", ink="#f0efec", ink2="#c3c2b7", muted="#898781",
            grid="#2c2c2a", axis="#383835")


def stats(log):
    """(host_pages, gc_pages) of every '=== FEMU FTL STATS ===' block."""
    out, cur = [], None
    for line in Path(log).read_text(errors="replace").splitlines():
        if "=== FEMU FTL STATS ===" in line:
            cur = {}
            out.append(cur)
        elif "=== FEMU FTL" in line:
            cur = None
        elif cur is not None and (m := KEY.search(line)):
            cur[m.group(1)] = float(m.group(2))
    return [(s["host_write_pages"], s.get("gc_write_pages", 0.0))
            for s in out if "host_write_pages" in s]


def curves(pts, window_gib, step_gib=2.0):
    """Sample every step_gib: (host GiB, cumulative WAF, windowed WAF or None)."""
    res, j, nxt = [], 0, 0.0
    for i, (h, g) in enumerate(pts):
        x = h / GIB
        if x < nxt:
            continue
        nxt = x + step_gib
        cum = (h + g) / h
        while j < i and pts[j + 1][0] <= h - window_gib * GIB:
            j += 1
        h0, g0 = pts[j]
        win = (h - h0 + g - g0) / (h - h0) if h - h0 >= window_gib * GIB * 0.99 else None
        res.append((x, cum, win))
    return res


def nice_max(v, step):
    return step * (int(v / step) + 1)


def svg(runs, window_gib):
    W, PH, L, R, T, GAP = 760, 250, 56, 120, 64, 70
    # legend entries (swatch + name), wrapped onto extra rows when they overflow
    legend, lx, ly = [], L, 44
    for name, _ in runs:
        w = 24 + 8 * len(name) + 24
        if lx > L and lx + w > W:
            lx, ly = L, ly + 18
        legend.append((lx, ly, name))
        lx += w
    T += ly - 44
    H = T + 2 * PH + GAP + 46
    xmax = nice_max(max(c[-1][0] for _, c in runs), 100)
    ymax = nice_max(max(max(p[1], p[2] or 0) for _, c in runs for p in c), 1)
    pw = W - L - R

    def X(v):
        return L + v / xmax * pw

    def Y(v, top):
        return top + PH - v / ymax * PH

    css_vars = lambda p: ";".join(f"--{k}:{v}" for k, v in p.items())
    o = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" '
         f'font-family="system-ui, sans-serif" role="img" '
         f'aria-label="WAF over host writes, {", ".join(n for n, _ in runs)}">',
         "<style>",
         f"svg{{{css_vars(LIGHT)};"
         + ";".join(f"--s{i}:{c[0]}" for i, c in enumerate(SERIES)) + "}",
         f"@media (prefers-color-scheme: dark){{svg{{{css_vars(DARK)};"
         + ";".join(f"--s{i}:{c[1]}" for i, c in enumerate(SERIES)) + "}}",
         ".bg{fill:var(--surface)} .t{fill:var(--ink)} .t2{fill:var(--ink2)}",
         ".m{fill:var(--muted)} .g{stroke:var(--grid);stroke-width:1}",
         ".ax{stroke:var(--axis);stroke-width:1}",
         ".ln{fill:none;stroke-width:2;stroke-linejoin:round;stroke-linecap:round}",
         "</style>",
         f'<rect class="bg" width="{W}" height="{H}"/>',
         f'<text class="t" x="{L}" y="24" font-size="16" font-weight="600">'
         f"WAF vs host writes</text>"]
    # legend (>= 2 series): swatch + name, in ink
    for i, (lx, ly, name) in enumerate(legend):
        o.append(f'<line x1="{lx}" y1="{ly}" x2="{lx + 18}" y2="{ly}" class="ln" '
                 f'style="stroke:var(--s{i})"/>')
        o.append(f'<text class="t2" x="{lx + 24}" y="{ly + 4}" font-size="12">{name}</text>')

    panels = [("Cumulative WAF (since power-on)", 1),
              (f"WAF of the last {window_gib:g} GiB written", 2)]
    for k, (title, col) in enumerate(panels):
        top = T + k * (PH + GAP) + 18
        o.append(f'<text class="t" x="{L}" y="{top - 8}" font-size="13" '
                 f'font-weight="600">{title}</text>')
        for yv in range(0, ymax + 1):
            y = Y(yv, top)
            o.append(f'<line class="{"ax" if yv == 0 else "g"}" x1="{L}" y1="{y:.1f}" '
                     f'x2="{L + pw}" y2="{y:.1f}"/>')
            o.append(f'<text class="m" x="{L - 8}" y="{y + 4:.1f}" font-size="11" '
                     f'text-anchor="end">{yv}</text>')
        for xv in range(0, xmax + 1, 100):
            o.append(f'<text class="m" x="{X(xv):.1f}" y="{top + PH + 16}" '
                     f'font-size="11" text-anchor="middle">{xv}</text>')
        o.append(f'<text class="m" x="{L + pw / 2}" y="{top + PH + 32}" font-size="11" '
                 f'text-anchor="middle">host writes (GiB)</text>')
        ends = []
        for i, (name, c) in enumerate(runs):
            seq = [(p[0], p[col]) for p in c if p[col] is not None]
            if not seq:
                continue
            d = "M" + " L".join(f"{X(x):.1f},{Y(v, top):.1f}" for x, v in seq)
            o.append(f'<path class="ln" style="stroke:var(--s{i})" d="{d}">'
                     f"<title>{name}</title></path>")
            x, v = seq[-1]
            o.append(f'<circle cx="{X(x):.1f}" cy="{Y(v, top):.1f}" r="4" '
                     f'style="fill:var(--s{i});stroke:var(--surface);stroke-width:2">'
                     f"<title>{name}: {v:.2f} at {x:.0f} GiB</title></circle>")
            ends.append([Y(v, top), f"{name} {v:.2f}", X(x)])
        # direct end labels, nudged apart so they never overlap
        ends.sort()
        for a, b in zip(ends, ends[1:]):
            if b[0] - a[0] < 14:
                b[0] = a[0] + 14
        for y, txt, x in ends:
            o.append(f'<text class="t2" x="{x + 8:.1f}" y="{y + 4:.1f}" '
                     f'font-size="11">{txt}</text>')
    o.append("</svg>")
    return "\n".join(o)


def main(argv):
    window = 20.0
    if "--window" in argv:
        i = argv.index("--window")
        window = float(argv[i + 1])
        del argv[i:i + 2]
    if len(argv) < 2:
        sys.exit(__doc__)
    out, runs = Path(argv[0]), []
    for spec in argv[1:]:
        name, _, log = spec.partition("=")
        pts = stats(log)
        if len(pts) < 2:
            sys.exit(f"{log}: fewer than 2 STATS blocks")
        runs.append((name, curves(pts, window)))
    if len(runs) > len(SERIES):
        sys.exit(f"at most {len(SERIES)} runs per chart")
    out.write_text(svg(runs, window))
    with out.with_suffix(".csv").open("w") as f:
        f.write("run,host_gib,waf_cumulative,waf_window\n")
        for name, c in runs:
            for x, cum, win in c:
                f.write(f"{name},{x:.2f},{cum:.4f},{'' if win is None else f'{win:.4f}'}\n")
    print(f"{out} and {out.with_suffix('.csv')}")


if __name__ == "__main__":
    main(sys.argv[1:])
