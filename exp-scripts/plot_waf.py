#!/usr/bin/env python3
"""WAF over host writes, from the periodic STATS lines in femu.log.

usage: python3 plot_waf.py OUT.svg LABEL=path/to/femu.log [LABEL=...]
                           [--window GIB] [--at GIB] [--colors 0,m,1] [--note TEXT]

Two panels on the same axes: cumulative WAF since power-on, and the WAF of
the last --window GiB of host writes (default 20). The x axis is host writes,
not time, so runs that wrote different amounts are compared at the same point.
--at marks one point on the x axis and prints every run's value there (the
runs end at different points). --colors gives each run a palette slot, so a
run keeps its color across figures; m is gray, for a run shown as context.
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


def nearest(xs, at):
    """Index of the block nearest to at GiB, so that point is always sampled."""
    return None if at is None else min(range(len(xs)), key=lambda i: abs(xs[i] - at))


def curves(pts, window_gib, at=None, step_gib=2.0):
    """Sample every step_gib: (host GiB, cumulative WAF, windowed WAF or None)."""
    res, j, nxt = [], 0, 0.0
    keep = nearest([h / GIB for h, _ in pts], at)
    for i, (h, g) in enumerate(pts):
        x = h / GIB
        if x < nxt and i != keep:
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


def ticks(v):
    """Axis step for a maximum of v: 10 lines or fewer."""
    return next(s for s in (1, 2, 5, 10, 20, 50, 100) if v / s <= 10)


def value_at(c, x, col):
    """Value of the sampled curve c nearest to x, None if the run ended before."""
    if c[-1][0] < x:
        return None
    return min(c, key=lambda p: abs(p[0] - x))[col]


def svg(runs, panels, heading, at=None, colors=None, note=None):
    """panels: (title, column of the curve points, number format, one y scale)."""
    colors = colors or [str(i) for i in range(len(runs))]
    stroke = ["var(--muted)" if c == "m" else f"var(--s{c})" for c in colors]
    W, PH, L, R, T, GAP = 760, 250, 56, 120, 64, 70
    # legend entries (swatch + name), wrapped onto extra rows when they overflow
    legend, lx, ly = [], L, 44
    for name, _ in runs:
        w = 24 + 8 * len(name) + 24
        if lx > L and lx + w > W:
            lx, ly = L, ly + 18
        legend.append((lx, ly, name))
        lx += w
    if note:
        T += 18
    T += ly - 44
    H = T + 2 * PH + GAP + 60
    xmax = nice_max(max(c[-1][0] for _, c in runs), 100)
    top_of = {}
    for _, col, _, scale in panels:
        v = max(p[col] or 0 for _, c in runs for p in c)
        top_of[scale] = max(top_of.get(scale, 0), v)
    pw = W - L - R

    def X(v):
        return L + v / xmax * pw

    def Y(v, top, ymax):
        return top + PH - v / ymax * PH

    css_vars = lambda p: ";".join(f"--{k}:{v}" for k, v in p.items())
    o = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" '
         f'font-family="system-ui, sans-serif" role="img" '
         f'aria-label="{heading}, {", ".join(n for n, _ in runs)}">',
         "<style>",
         f"svg{{{css_vars(LIGHT)};"
         + ";".join(f"--s{i}:{c[0]}" for i, c in enumerate(SERIES)) + "}",
         f"@media (prefers-color-scheme: dark){{svg{{{css_vars(DARK)};"
         + ";".join(f"--s{i}:{c[1]}" for i, c in enumerate(SERIES)) + "}}",
         ".bg{fill:var(--surface)} .t{fill:var(--ink)} .t2{fill:var(--ink2)}",
         ".m{fill:var(--muted)} .g{stroke:var(--grid);stroke-width:1}",
         ".ax{stroke:var(--axis);stroke-width:1}",
         ".ln{fill:none;stroke-width:2;stroke-linejoin:round;stroke-linecap:round}",
         # labels that can sit on a line get an outline in the surface color
         ".h{paint-order:stroke;stroke:var(--surface);stroke-width:4;stroke-linejoin:round}",
         "</style>",
         f'<rect class="bg" width="{W}" height="{H}"/>',
         f'<text class="t" x="{L}" y="24" font-size="16" font-weight="600">'
         f"{heading}</text>"]
    # legend (>= 2 series): swatch + name, in ink
    for i, (lx, ly, name) in enumerate(legend):
        o.append(f'<line x1="{lx}" y1="{ly}" x2="{lx + 18}" y2="{ly}" class="ln" '
                 f'style="stroke:{stroke[i]}"/>')
        o.append(f'<text class="t2" x="{lx + 24}" y="{ly + 4}" font-size="12">{name}</text>')

    if note:
        o.append(f'<text class="m" x="{L}" y="{ly + 22}" font-size="11">{note}</text>')

    for k, (title, col, fmt, scale) in enumerate(panels):
        step = ticks(top_of[scale])
        ymax = nice_max(top_of[scale], step)
        top = T + k * (PH + GAP) + 18
        o.append(f'<text class="t" x="{L}" y="{top - 8}" font-size="13" '
                 f'font-weight="600">{title}</text>')
        for yv in range(0, ymax + 1, step):
            y = Y(yv, top, ymax)
            o.append(f'<line class="{"ax" if yv == 0 else "g"}" x1="{L}" y1="{y:.1f}" '
                     f'x2="{L + pw}" y2="{y:.1f}"/>')
            o.append(f'<text class="m" x="{L - 8}" y="{y + 4:.1f}" font-size="11" '
                     f'text-anchor="end">{yv}</text>')
        for xv in range(0, xmax + 1, 100):
            o.append(f'<text class="m" x="{X(xv):.1f}" y="{top + PH + 16}" '
                     f'font-size="11" text-anchor="middle">{xv}</text>')
        o.append(f'<text class="m" x="{L + pw / 2}" y="{top + PH + 32}" font-size="11" '
                 f'text-anchor="middle">host writes (GiB)</text>')
        if at is not None:
            o.append(f'<line class="ax" x1="{X(at):.1f}" y1="{top}" x2="{X(at):.1f}" '
                     f'y2="{top + PH}"/>')
            o.append(f'<text class="t2" x="{X(at) - 6:.1f}" y="{top + PH - 6}" '
                     f'font-size="11" text-anchor="end">at {at:g} GiB</text>')
        ends, marks = [], []
        for i, (name, c) in enumerate(runs):
            seq = [(p[0], p[col]) for p in c if p[col] is not None]
            if not seq:
                continue
            d = "M" + " L".join(f"{X(x):.1f},{Y(v, top, ymax):.1f}" for x, v in seq)
            o.append(f'<path class="ln" style="stroke:{stroke[i]}" d="{d}">'
                     f"<title>{name}</title></path>")
            x, v = seq[-1]
            dots = [(x, v)]
            va = None if at is None else value_at(c, at, col)
            if va is not None:
                dots.append((at, va))
                marks.append([Y(va, top, ymax), f"{va:{fmt}}"])
            for dx, dv in dots:
                o.append(f'<circle cx="{X(dx):.1f}" cy="{Y(dv, top, ymax):.1f}" r="4" '
                         f'style="fill:{stroke[i]};stroke:var(--surface);stroke-width:2">'
                         f"<title>{name}: {dv:{fmt}} at {dx:.0f} GiB</title></circle>")
            # with --at the values are printed there and the ends carry names
            # only; a run that ends early is named above its end, so the name
            # does not cover the longer runs to its right
            if at is None:
                ends.append([Y(v, top, ymax), f"{name} {v:{fmt}}", X(x)])
            elif x < 0.97 * max(p[-1][0] for _, p in runs):
                o.append(f'<text class="t2 h" x="{X(x):.1f}" y="{Y(v, top, ymax) - 10:.1f}" '
                         f'font-size="11" text-anchor="middle">{name}</text>')
            else:
                ends.append([Y(v, top, ymax), name, X(x)])
        # direct end labels, nudged apart so they never overlap
        ends.sort()
        for a, b in zip(ends, ends[1:]):
            if b[0] - a[0] < 14:
                b[0] = a[0] + 14
        marks.sort()
        for a, b in zip(marks, marks[1:]):
            if b[0] - a[0] < 14:
                b[0] = a[0] + 14
        for y, txt in marks:
            o.append(f'<text class="t h" x="{X(at) - 8:.1f}" y="{y - 2:.1f}" font-size="12" '
                     f'font-weight="600" text-anchor="end">{txt}</text>')
        for y, txt, x in ends:
            o.append(f'<text class="t2 h" x="{x + 8:.1f}" y="{y + 4:.1f}" '
                     f'font-size="11">{txt}</text>')
    o.append("</svg>")
    return "\n".join(o)


def options(argv):
    """Take --at, --colors, --note and --window out of argv."""
    opt = {"--window": "20", "--at": None, "--colors": None, "--note": None}
    for k in opt:
        if k in argv:
            i = argv.index(k)
            opt[k] = argv[i + 1]
            del argv[i:i + 2]
    return (float(opt["--window"]), float(opt["--at"]) if opt["--at"] else None,
            opt["--colors"].split(",") if opt["--colors"] else None, opt["--note"])


def check_runs(runs, colors):
    if len(runs) > len(SERIES):
        sys.exit(f"at most {len(SERIES)} runs per chart")
    if colors and len(colors) != len(runs):
        sys.exit("--colors needs one entry per run")


def main(argv):
    window, at, colors, note = options(argv)
    if len(argv) < 2:
        sys.exit(__doc__)
    out, runs = Path(argv[0]), []
    for spec in argv[1:]:
        name, _, log = spec.partition("=")
        pts = stats(log)
        if len(pts) < 2:
            sys.exit(f"{log}: fewer than 2 STATS blocks")
        runs.append((name, curves(pts, window, at)))
    check_runs(runs, colors)
    panels = [("Cumulative WAF (since power-on)", 1, ".2f", "waf"),
              (f"WAF of the last {window:g} GiB written", 2, ".2f", "waf")]
    out.write_text(svg(runs, panels, "WAF vs host writes", at, colors, note))
    with out.with_suffix(".csv").open("w") as f:
        f.write("run,host_gib,waf_cumulative,waf_window\n")
        for name, c in runs:
            for x, cum, win in c:
                f.write(f"{name},{x:.2f},{cum:.4f},{'' if win is None else f'{win:.4f}'}\n")
    print(f"{out} and {out.with_suffix('.csv')}")


if __name__ == "__main__":
    main(sys.argv[1:])
