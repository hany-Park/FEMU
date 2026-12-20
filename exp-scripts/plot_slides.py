#!/usr/bin/env python3
"""Charts for the presentation slides (Korean labels, 2:1, light only).

usage: python3 plot_slides.py [RESULTS_DIR [OUT_DIR]]

Reads femu.log and measure.json of the server runs and writes one SVG and one
CSV (the plotted numbers) per slide. Every number is read from the results.
A version has the same color in every chart.
"""
import csv
import json
import sys
from pathlib import Path

from plot_ec import curve as ec_curve
from plot_waf import GIB, LIGHT, SERIES, curves, nice_max, stats, ticks, value_at

AT = 700                                  # GiB of host writes compared
W, H = 1280, 640
FONT = "'Malgun Gothic','Noto Sans KR',sans-serif"
BLUE, ORANGE, GREEN = (c[0] for c in SERIES[:3])
GRAY = LIGHT["muted"]
INK, INK2, GRID, AXIS, SURF = (LIGHT[k] for k in ("ink", "ink2", "grid", "axis", "surface"))

# name on the slide, run folder, color
BASE = ("baseline", "baseline/assign/rep2", BLUE)
SEP = ("분리", "hotcold1/assign/rep1", GRAY)
FREQ = ("+ 빈도 판별", "hotcold2-N4/assign/rep2", GRAY)
WEAR = ("+ 웨어 레벨링", "hotcold3/assign/rep1", ORANGE)
ECJ = ("+ 판별에 erase 횟수", "hotcold4/assign/rep1", GRAY)
CB = ("+ Cost-Benefit GC", "hotcold5/assign/rep1", GREEN)
ROOT = OUT = None


def text(x, y, s, size=17, fill=INK2, anchor="start", bold=False, halo=False):
    extra = ' font-weight="700"' if bold else ""
    if halo:
        extra += (f' paint-order="stroke" stroke="{SURF}" stroke-width="5" '
                  'stroke-linejoin="round"')
    return (f'<text x="{x:.1f}" y="{y:.1f}" font-size="{size}" fill="{fill}" '
            f'text-anchor="{anchor}"{extra}>{s}</text>')


def line(x1, y1, x2, y2, color, w=1):
    return (f'<line x1="{x1:.1f}" y1="{y1:.1f}" x2="{x2:.1f}" y2="{y2:.1f}" '
            f'stroke="{color}" stroke-width="{w}"/>')


def bar(x, y, w, h, color, round_end=True):
    """Horizontal bar, square at the baseline and rounded at the data end."""
    r = min(4, w) if round_end else 0
    return (f'<path fill="{color}" d="M{x:.1f},{y:.1f}h{w - r:.1f}q{r},0 {r},{r}'
            f'v{h - 2 * r:.1f}q0,{r} -{r},{r}h-{w - r:.1f}z"/>')


def width(s, size):
    return sum(size if ord(c) > 0x2E80 else size * 0.56 for c in s)


def legend(entries, x=60, y=70):
    o = []
    for name, color in entries:
        o.append(f'<rect x="{x:.0f}" y="{y - 13}" width="22" height="14" rx="3" fill="{color}"/>')
        o.append(text(x + 30, y, name, 18))
        x += 30 + width(name, 18) + 34
    return o


def save(name, title, body, rows, note=None):
    o = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" '
         f'font-family="{FONT}" role="img" aria-label="{title}">',
         f'<rect width="{W}" height="{H}" fill="{SURF}"/>',
         text(60, 38, title, 25, INK, bold=True), *body]
    if note:
        o.append(text(60, H - 14, note, 15, GRAY))
    (OUT / f"{name}.svg").write_text("\n".join(o) + "\n</svg>\n")
    with (OUT / f"{name}.csv").open("w", newline="") as f:
        csv.writer(f).writerows(rows)
    print(OUT / f"{name}.svg")


def line_panel(x0, pw, title, runs, col, fmt, ymax=None, block=False):
    """runs: (name, color, points). The values at AT are printed. With block
    they are listed with their names beside the mark (for lines that overlap)."""
    top, ph = 130, 400
    xmax = nice_max(max(c[-1][0] for *_, c in runs), 100)
    v = max(p[col] or 0 for *_, c in runs for p in c)
    step = ticks(ymax or v)
    ymax = ymax or nice_max(v, step)

    def X(a):
        return x0 + a / xmax * pw

    def Y(a):
        return top + ph - a / ymax * ph

    o = [text(x0, top - 18, title, 19, INK, bold=True)]
    for yv in range(0, ymax + 1, step):
        o.append(line(x0, Y(yv), x0 + pw, Y(yv), AXIS if yv == 0 else GRID))
        o.append(text(x0 - 10, Y(yv) + 5, yv, 15, GRAY, "end"))
    for xv in range(0, xmax + 1, 200):
        o.append(text(X(xv), top + ph + 24, xv, 15, GRAY, "middle"))
    o.append(text(x0 + pw / 2, top + ph + 50, "호스트가 쓴 양 (GiB)", 16, GRAY, "middle"))
    o.append(line(X(AT), top, X(AT), top + ph, AXIS, 1.5))
    o.append(text(X(AT) + 8, top + ph - 10, f"{AT}GiB", 15, GRAY))
    late, vals = [], []
    for name, color, c in runs:
        seq = [(p[0], p[col]) for p in c if p[col] is not None]
        o.append(f'<path fill="none" stroke="{color}" stroke-width="3" stroke-linejoin="round" '
                 'd="M' + " L".join(f"{X(a):.1f},{Y(b):.1f}" for a, b in seq) + '"/>')
        va = value_at(c, AT, col)
        late.append(f'<circle cx="{X(AT):.1f}" cy="{Y(va):.1f}" r="6" fill="{color}" '
                    f'stroke="{SURF}" stroke-width="2"/>')
        vals.append([Y(va), f"{va:{fmt}}", name, color])
    vals.sort()
    if block:
        y = vals[-1][0] + 34
        for vy, s, name, color in vals:
            if color == BLUE:
                late.append(text(X(AT) - 12, vy - 8, s, 19, INK, "end", True, True))
                continue
            late.append(f'<rect x="{X(AT) + 14:.1f}" y="{y - 12:.1f}" width="14" height="12" '
                        f'rx="2" fill="{color}"/>')
            late.append(text(X(AT) + 35, y, f"{name}: {s}", 16, INK, halo=True))
            y += 25
    else:
        for a, b in zip(vals, vals[1:]):
            b[0] = max(b[0], a[0] + 24)
        late += [text(X(AT) - 12, y - 4, s, 20, INK, "end", True, True) for y, s, *_ in vals]
    return o + late


def bar_panel(x0, pw, title, rows, fmt, label_w=0, top=130, rh=68, bh=34):
    """rows: (name, value or None, color, extra text). label_w: room for names."""
    vmax = max(r[1] or 0 for r in rows)
    room = pw - label_w - 140
    o = [text(x0, top - 18, title, 19, INK, bold=True)]
    left = x0 + label_w
    for i, (name, v, color, extra) in enumerate(rows):
        y = top + 14 + i * rh
        if label_w:
            o.append(text(left - 14, y + bh / 2 + 6, name, 18, INK, "end"))
        if v is None:
            o.append(text(left + 10, y + bh / 2 + 6, "측정 안 함", 16, GRAY))
            continue
        w = v / vmax * room
        s = f"{v:{fmt}}"
        o.append(bar(left, y, w, bh, color))
        o.append(text(left + w + 10, y + bh / 2 + 7, s, 20, INK, bold=True))
        o.append(text(left + w + 20 + width(s, 20), y + bh / 2 + 6, extra, 16))
    o.append(line(left, top + 4, left, top + 24 + (len(rows) - 1) * rh + bh, AXIS, 1.5))
    return o


def waf(run):
    return curves(stats(ROOT / run / "femu.log"), 20, AT)


def job(run):
    return json.loads((ROOT / run / "measure.json").read_text())["jobs"][0]["write"]


def hot_percent(run):
    """Share of the host writes that went to the hot line, whole run."""
    last = {}
    for ln in (ROOT / run / "femu.log").read_text(errors="replace").splitlines():
        for k in ("host_write_pages", "hot_write_pages"):
            if f"FTL-Log: {k}" in ln:
                last[k] = float(ln.split(":")[-1])
    return last["hot_write_pages"] / last["host_write_pages"] * 100


def change(v, ref):
    return "" if v is None or v == ref else f"({(v / ref - 1) * 100:+.0f}%)".replace("-", "−")


def points(runs):
    return [[n, *("" if v is None else round(v, 4) for v in p)] for n, _, c in runs for p in c]


def main(argv):
    global ROOT, OUT
    repo = Path(__file__).resolve().parent.parent
    ROOT = Path(argv[0]) if argv else repo / "exp-results/server"
    OUT = Path(argv[1]) if len(argv) > 1 else repo / "exp-results/figures/slides"
    OUT.mkdir(parents=True, exist_ok=True)
    cond = "서버 실측, zipf:0.99, 1시간 실행"
    waf_head = ["version", "host_gib", "waf_cumulative", "waf_window_20gib"]

    # the threshold. Ordered values, so light to dark in one hue.
    ns = [BASE, ("2번", "hotcold2/assign/rep1", "#f9bf9f"),
          ("4번", "hotcold2-N4/assign/rep2", ORANGE),
          ("8번", "hotcold2-N8/assign/rep1", "#b04a14"),
          ("16번", "hotcold2-N16/assign/rep1", "#6b2a08")]
    title = "hot 기준 횟수를 바꿔도 WAF는 거의 같음"
    note = f"{cond}. 2, 4, 8, 16번 = hot으로 판단하는 최근 쓰기 횟수"
    runs = [(n, c, waf(r)) for n, r, c in ns]
    save("threshold_lines", title,
         legend([(n, c) for n, _, c in ns])
         + line_panel(75, 515, "누적 WAF", runs, 1, ".2f", 9, True)
         + line_panel(700, 515, "최근 20GiB 구간의 WAF", runs, 2, ".1f", 9, True),
         [waf_head] + points(runs), note)
    at = [(n, value_at(c, AT, 1), col, "") for n, col, c in runs]
    hot = [(n, hot_percent(r), c, "") for n, r, c in ns[1:]]
    save("threshold_bars", title,
         bar_panel(60, 640, f"누적 WAF ({AT}GiB)", at, ".2f", 110, rh=84, bh=42)
         + bar_panel(730, 510, "hot으로 판단한 쓰기의 비율 (%)", hot, ".0f", 70, rh=84, bh=42),
         [["version", "waf_700gib", "hot_write_percent_1h"]]
         + [[a[0], round(a[1], 4), h] for a, h in
            zip(at, [""] + [round(h[1], 2) for h in hot])], note)

    # wear
    vs = [BASE, FREQ, WEAR]
    runs = [(n, c, ec_curve(ROOT / r / "femu.log", AT)) for n, r, c in vs]
    save("wear", "웨어 레벨링: 가장 많이 지운 line의 erase 횟수 감소",
         legend([(n, c) for n, _, c in vs])
         + line_panel(75, 515, "가장 많이 지운 line의 erase 횟수", runs, 1, ".0f")
         + line_panel(700, 515, "line별 erase 횟수의 표준편차", runs, 2, ".2f"),
         [["version", "host_gib", "ec_max", "ec_std", "ec_min", "ec_mean"]] + points(runs), cond)

    # WAF
    vs = [BASE, WEAR, CB]
    key = [("baseline", BLUE), ("분리 + 빈도 판별 + 웨어 레벨링", ORANGE),
           ("+ Cost-Benefit GC", GREEN)]
    runs = [(n, c, waf(r)) for n, r, c in vs]
    save("waf", "호스트 쓰기량에 따른 WAF 비교",
         legend(key)
         + line_panel(75, 515, "누적 WAF", runs, 1, ".2f", 9)
         + line_panel(700, 515, "최근 20GiB 구간의 WAF", runs, 2, ".1f", 9),
         [waf_head] + points(runs), cond)

    # what each step gave
    steps = [BASE, SEP, FREQ, WEAR, ECJ, CB]
    w, ec = {}, {}
    for n, r, _ in steps:
        w[n] = value_at(waf(r), AT, 1)
        c = ec_curve(ROOT / r / "femu.log", AT)
        ec[n] = value_at(c, AT, 1) if c else None
    b = BASE[0]
    save("steps", "단계별 효과: 기법을 하나씩 더했을 때",
         bar_panel(60, 720, "누적 WAF",
                   [(n, w[n], c, change(w[n], w[b])) for n, _, c in steps], ".2f", 190)
         + bar_panel(820, 420, "가장 많이 지운 line의 erase 횟수",
                     [(n, ec[n], c, change(ec[n], ec[b])) for n, _, c in steps], ".0f"),
         [["version", "waf_700gib", "ec_max_700gib"]]
         + [[n, round(w[n], 4), "" if ec[n] is None else ec[n]] for n, *_ in steps],
         f"{cond}, 호스트 쓰기 {AT}GiB 시점. +는 앞 단계에 더한 것, 괄호는 baseline 대비")

    # performance. Host and GC are parts of one total, not versions, so
    # they get their own pair (dark and light gray).
    perf = []
    for n, r, c in vs:
        h, g = (x / GIB for x in stats(ROOT / r / "femu.log")[-1])
        j = job(r)
        perf.append((n, h, g, j["iops"], j["clat_ns"]["mean"] / 1e6, c))
    host, gc = INK2, GRID
    t = "1시간 동안 NAND에 쓴 양 (GiB)"
    o = [text(60, 92, t, 19, INK, bold=True)]
    o += legend([("호스트 쓰기", host), ("GC 복사", gc)], 60 + width(t, 19) + 40, 92)
    k = 850 / max(p[1] + p[2] for p in perf)
    for i, (n, h, g, *_) in enumerate(perf):
        y = 112 + i * 58
        o += [text(236, y + 24, n, 18, INK, "end"), bar(250, y, h * k - 1, 36, host, False),
              bar(250 + h * k + 1, y, g * k - 1, 36, gc),
              text(250 + h * k / 2, y + 25, f"{h:,.0f}", 18, "#ffffff", "middle", True),
              text(250 + (h + g / 2) * k, y + 25, f"{g:,.0f}", 18, INK, "middle"),
              text(250 + (h + g) * k + 12, y + 25, f"합계 {h + g:,.0f}", 17, INK)]
    p0 = perf[0]
    o += bar_panel(60, 690, "IOPS", [(p[0], p[3], p[5], change(p[3], p0[3])) for p in perf],
                   ",.0f", 190, 370, 58)
    o += bar_panel(800, 440, "평균 지연 (ms)",
                   [(p[0], p[4], p[5], change(p[4], p0[4])) for p in perf], ".0f", 0, 370, 58)
    save("performance", "성능 변화: GC 복사가 줄어든 만큼 호스트 쓰기가 늘어남", o,
         [["version", "host_gib", "gc_gib", "iops", "mean_latency_ms"]]
         + [[n, round(h, 1), round(g, 1), round(i), round(m, 1)] for n, h, g, i, m, _ in perf],
         f"{cond}. +는 앞 단계에 더한 것, 괄호는 baseline 대비")

    # latency percentiles
    pct = [("중앙값 (p50)", "50.000000"), ("p90", "90.000000"),
           ("p99", "99.000000"), ("p99.9", "99.900000")]
    val = {n: [job(r)["clat_ns"]["percentile"][q] / 1e6 for _, q in pct] for n, r, _ in vs}
    k = 900 / max(map(max, val.values()))
    o = legend(key)
    for i, (label, _) in enumerate(pct):
        y = 100 + i * 126
        o.append(text(190, y + 56, label, 19, INK, "end", True))
        for m, (n, _, c) in enumerate(vs):
            v = val[n][i]
            o.append(bar(210, y + m * 34, v * k, 31, c))
            o.append(text(220 + v * k, y + m * 34 + 22, f"{v:,.0f}ms", 18, INK, bold=True))
    o.append(line(210, 92, 210, 100 + 3 * 126 + 107, AXIS, 1.5))
    save("latency", "쓰기 지연 분포", o,
         [["version", *(q for q, _ in pct)]]
         + [[n, *(round(v, 1) for v in val[n])] for n in val],
         f"{cond}, fio 측정. 낮을수록 좋음")


if __name__ == "__main__":
    main(sys.argv[1:])
