#!/usr/bin/env python3
"""Erase count per line over host writes, from the STATS lines in femu.log.

usage: python3 plot_ec.py OUT.svg LABEL=path/to/femu.log [LABEL=...]
                          [--at GIB] [--colors 0,2,1] [--note TEXT]

Two panels: the erase count of the most-erased line, and the standard
deviation over all lines. The logs need the ec_* counters (exp/baseline
fb17ebb8c or later). Options as in plot_waf.py. Also writes OUT.csv with the
plotted points plus the minimum and the mean.
"""
import re
import sys
from pathlib import Path

from plot_waf import GIB, KEY, check_runs, nearest, options, svg

COLS = ("ec_max", "ec_std", "ec_min", "ec_mean")


def curve(log, at=None, step_gib=2.0):
    """Every step_gib: (host GiB, ec_max, ec_std, ec_min, ec_mean)."""
    blocks, cur = [], None
    for line in Path(log).read_text(errors="replace").splitlines():
        if re.search(r"=== FEMU FTL \w+ ===", line):
            cur = {} if " STATS " in line else None
            if cur is not None:
                blocks.append(cur)
        elif cur is not None and (m := KEY.search(line)):
            cur[m.group(1)] = float(m.group(2))
    blocks = [b for b in blocks if all(k in b for k in COLS)]
    keep = nearest([b["host_write_pages"] / GIB for b in blocks], at) if blocks else None
    res, nxt = [], 0.0
    for i, b in enumerate(blocks):
        x = b["host_write_pages"] / GIB
        if x >= nxt or i == keep:
            nxt = x + step_gib
            res.append((x, *(b[k] for k in COLS)))
    return res


def main(argv):
    _, at, colors, note = options(argv)
    if len(argv) < 2:
        sys.exit(__doc__)
    out, runs = Path(argv[0]), []
    for spec in argv[1:]:
        name, _, log = spec.partition("=")
        c = curve(log, at)
        if not c:
            sys.exit(f"{log}: no STATS block with ec_* counters")
        runs.append((name, c))
    check_runs(runs, colors)
    panels = [("Erase count of the most-erased line", 1, ".0f", "max"),
              ("Standard deviation of the erase count over lines", 2, ".2f", "std")]
    out.write_text(svg(runs, panels, "Wear per line vs host writes", at, colors, note))
    with out.with_suffix(".csv").open("w") as f:
        f.write("run,host_gib," + ",".join(COLS) + "\n")
        for name, c in runs:
            for x, *v in c:
                f.write(f"{name},{x:.2f}," + ",".join(f"{a:g}" for a in v) + "\n")
    print(f"{out} and {out.with_suffix('.csv')}")


if __name__ == "__main__":
    main(sys.argv[1:])
