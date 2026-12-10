#!/usr/bin/env python3
# /// script
# requires-python = ">=3.9"
# dependencies = ["matplotlib>=3.6"]
# ///
"""Draw every chart of an informative-slides deck with matplotlib's default style and put the SVG into the deck.

Usage: uv run render_charts.py <deck.html>        (or: python3 render_charts.py <deck.html> with matplotlib installed)

Each <div class="chart" data-chart='{…}'> gets an inline <svg class="mpl"> drawn from its data. The look is matplotlib's
default style (axes box, ticks, grid off, legend box, 10 pt text). Only the series colours come from the deck's colour
names (c1~c4, new, crit, muted), so a colour means the same thing in charts, text and figures; a series without a colour
takes the default colour cycle (C0, C1, …). A chart inside a scene slide (<section class="slide scene">) is drawn with
matplotlib's dark_background style on the scene's background, with the scene's values of the same colour names, and
line-based like the scene figures (rules/scenes.md): bars are outlined in their colour over a faint fill, the top and
right spines are off, and the legend sits in one row above the axes without a box, so it stays put across the steps.

The figure size is the chart's box on the slide, measured in Chrome at a 1600 px wide slide, at 144 px per inch, so the
10 pt text of every chart shows at the same size (1.25% of the slide width). Run it after the layout is final, and again
after any change to a chart's data or to a slide that holds a chart. check_deck.py reports charts that are not drawn or
whose data changed after drawing. Without Chrome every chart is drawn at matplotlib's default figure size.

Data format (one object per chart):
  bar:     {"type":"bar","categories":["A","B"],"series":[{"name":"기존","values":[3,5],"color":"c4"}],
            "y":{"label":"시간","unit":"ms","min":0},"highlight":[1]}
  line:    {"type":"line","x":[1,2,3],"series":[{"name":"학습","values":[0.9,0.6,0.4],"color":"c1","dash":true}],
            "x_label":"epoch","y":{"label":"손실"}}
  scatter: {"type":"scatter","series":[{"name":"A","points":[[0.1,0.3],[0.4,0.2]],"color":"c2","hollow":true}],
            "x":{"label":"x","min":0,"max":1},"y":{"label":"y"},"diagonal":true}
  refs (all types): [{"y":0.25,"label":"우연 수준"}, {"y":[0.6,0.8],"label":"목표 범위"}, {"x":5,"label":"…"},
            {"label":"기존 방법: 미측정"}],
            a ref with a label and no value is an unmeasured baseline, named at the bottom right of the axes;
            each with an optional "color" and "hidden" (drawn invisible: it keeps its room, so the charts of a
            scene's steps share one layout while baselines appear one per step). A value is a dashed line, a pair is a band; names go right of the axes
            (horizontal) or above them (vertical). "diagonal" draws y = x (a string replaces its name).
  "highlight": [i] keeps the bars of category i at full colour and fades the others.
  "errors" (bar and line series): one value per value, drawn as an error bar of ± that value (for example the
            standard deviation over seeds). Name what it is in the axis label or the caption.
"""
import hashlib
import html
import io
import json
import pathlib
import re
import subprocess
import sys
import tempfile

PX_PER_IN = 144          # at a 1600 px slide: 10 pt text = 20 px = 1.25% of the slide width
REF_GRAY = "0.4"
FALLBACK = {"new": "#0284c7", "crit": "#dc2626", "c1": "#6d28d9", "c2": "#15803d", "c3": "#a16207", "c4": "#475569"}
MUTED = "#a3a9b3"
# 장면 장(어두운 바탕)의 그래프: matplotlib의 dark_background 스타일에 템플릿 .slide.scene과 같은 색
SCENE_BG = "#1c1e22"
SCENE = {"new": "#83c167", "crit": "#fc6255", "c1": "#9a72ac", "c2": "#5cd0b3", "c3": "#f4d35e", "c4": "#58c4dd",
         "muted": "#888888"}
KOREAN_FONTS = ["Apple SD Gothic Neo", "AppleGothic", "Noto Sans CJK KR", "Noto Sans KR", "NanumGothic",
                "Nanum Gothic", "Malgun Gothic", "Pretendard"]

# 여는 태그 안의 따옴표 값에 >가 있어도 태그 하나로 읽는다
OPEN_TAG = re.compile(r"""<div\b((?:[^>'"]|'[^']*'|"[^"]*")*)>""")
SKIP = re.compile(r"<template\b.*?</template>|<script\b.*?</script>|<style\b.*?</style>|<!--.*?-->", re.S)


def find_charts(src):
    """Charts in document order: (open_start, open_end, inner_end, spec_text, in_scene). inner ends at the next </div>."""
    skip = [m.span() for m in SKIP.finditer(src)]
    out = []
    sections = [(m.start(), "scene" in m.group(1).split()) for m in re.finditer(r'<section\b[^>]*\bclass="([^"]*)"', src)]
    for m in OPEN_TAG.finditer(src):
        if any(a <= m.start() < b for a, b in skip):
            continue
        attrs = m.group(1)
        cls = re.search(r"""\bclass=(?:"([^"]*)"|'([^']*)')""", attrs)
        data = re.search(r"""\bdata-chart=(?:'([^']*)'|"([^"]*)")""", attrs)
        if not cls or "chart" not in (cls.group(1) or cls.group(2) or "").split() or not data:
            continue
        end = src.find("</div>", m.end())
        scene = next((sc for st, sc in reversed(sections) if st < m.start()), False)
        out.append((m.start(), m.end(), end, html.unescape(data.group(1) if data.group(1) is not None else data.group(2)), scene))
    return out


def spec_hash(spec_text):
    try:
        norm = json.dumps(json.loads(spec_text), sort_keys=True, ensure_ascii=False)
    except ValueError:
        norm = spec_text
    return hashlib.sha1(norm.encode("utf-8")).hexdigest()[:12]


def deck_colors(src):
    root = re.search(r":root\{([^}]*)\}", src)
    out = dict(FALLBACK)
    for k, v in re.findall(r"--(new|crit|c[1-4]):\s*(#[0-9a-fA-F]{3,8})", root.group(1) if root else ""):
        out[k] = v
    out["muted"] = MUTED
    return out


def measure(deck):
    """Chart boxes (width, height, slide width) in px, from the template's ?measure mode in headless Chrome."""
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
    from check_deck import find_chrome
    chrome = find_chrome()
    if not chrome:
        return None, "no Chrome/Chromium/Edge found"
    with tempfile.TemporaryDirectory() as prof:
        try:
            out = subprocess.run([chrome, "--headless=new", "--disable-gpu", "--use-mock-keychain", "--password-store=basic",
                                  f"--user-data-dir={prof}", "--window-size=1600,900", "--virtual-time-budget=8000",
                                  "--dump-dom", pathlib.Path(deck).resolve().as_uri() + "?measure"],
                                 capture_output=True, text=True, timeout=90).stdout
        except (subprocess.TimeoutExpired, OSError) as e:
            return None, f"browser failed: {e}"
    m = re.search(r'data-chart-boxes="([^"]*)"', out)
    if not m:
        return None, "the deck has no ?measure mode; copy the current assets/template.html"
    if m.group(1) == "none":
        return [], None
    return [tuple(float(x) for x in b.split(",")) for b in m.group(1).split(";")], None


def fmt_num(v):
    v = round(float(v), 3)
    return f"{v:,.0f}" if abs(v) >= 1000 and v == int(v) else f"{v:g}"


def text_pt(s, size):
    """Rough width in points: Hangul one em, other characters 0.6 em."""
    return sum(1.0 if "가" <= ch <= "힣" or "ㄱ" <= ch <= "ㆎ" else 0.6 for ch in s) * size


def setup_matplotlib():
    try:
        import matplotlib
    except ImportError:
        sys.exit("matplotlib is not installed. Run: uv run render_charts.py <deck.html>  (or pip install matplotlib)")
    matplotlib.use("svg")
    from matplotlib import font_manager
    names = {f.name for f in font_manager.fontManager.ttflist}
    ko = next((n for n in KOREAN_FONTS if n in names), None)
    if not ko:
        print("WARN no Korean font found for matplotlib; Hangul in charts will show as boxes", file=sys.stderr)
    return ko


def draw(spec, size_in, colors, ko, dark=False):
    from matplotlib.colors import to_rgba
    import matplotlib.pyplot as plt
    from matplotlib.ticker import MaxNLocator

    plt.rcdefaults()
    bg, ref = "white", REF_GRAY
    if dark:
        plt.style.use("dark_background")
        bg, ref = SCENE_BG, "0.7"
        for k in ("figure.facecolor", "axes.facecolor", "savefig.facecolor"):
            plt.rcParams[k] = bg
        colors = SCENE
    plt.rcParams["font.family"] = ["DejaVu Sans"] + ([ko] if ko else [])   # 라틴 글자는 기본 글꼴, 한글만 대체 글꼴
    plt.rcParams["svg.hashsalt"] = "informative-slides"
    kind, series = spec.get("type"), spec.get("series", [])
    col = lambda name, j: colors.get(name, name) if name else f"C{j % 10}"
    fig, ax = plt.subplots(figsize=size_in, layout="constrained")

    yl = spec.get("y") or {}
    xspec = spec.get("x") if isinstance(spec.get("x"), dict) else {}
    xlabel = spec.get("x_label") or xspec.get("label") or ""

    if kind == "bar":
        cats, m = spec.get("categories", []), max(1, len(series))
        width, hl = 0.8 / m, spec.get("highlight")
        for j, s in enumerate(series):
            xs = [i + (j - (m - 1) / 2) * width for i in range(len(cats))]
            vals = [float("nan") if v is None else v for v in s["values"]]
            err = [float("nan") if e is None else e for e in s["errors"]] if s.get("errors") else None
            c_ = col(s.get("color"), j)
            look = dict(facecolor=to_rgba(c_, 0.22), edgecolor=c_, linewidth=1.6) if dark else dict(color=c_)
            bars = ax.bar(xs, vals, width, label=s.get("name"), **look,
                          yerr=err, capsize=4 if err else 0, error_kw={"ecolor": "0.85" if bg == SCENE_BG else "0.25", "elinewidth": 1})
            if hl:
                for i, b in enumerate(bars):
                    if i not in hl:
                        b.set_alpha(0.3)
            # 값 라벨이 기준선과 겹쳐도 읽히게 흰 바탕을 깐다
            ax.bar_label(bars, labels=["" if v is None else fmt_num(v) for v in s["values"]], padding=2,
                         bbox=dict(facecolor=bg, edgecolor="none", pad=0.6), zorder=5)
        ax.set_xticks(range(len(cats)), cats)
        # 값이 모두 null인 계열(장면에서 기준선만 먼저 보이는 단계)도 다음 단계와 같은 범주 위치에 둔다
        ax.set_xlim(-0.5, len(cats) - 0.5)
        ax.margins(y=0.1)   # 막대 위 값 라벨이 축 테두리에 닿지 않게 위쪽 여백을 둔다. 0은 막대 바닥에 고정된다
    elif kind == "line":
        xv = spec.get("x") if isinstance(spec.get("x"), list) else None
        for j, s in enumerate(series):
            x = xv or list(range(1, len(s["values"]) + 1))
            ax.plot(x, s["values"], label=s.get("name"), color=col(s.get("color"), j), linestyle="--" if s.get("dash") else "-")
            if s.get("errors"):
                ax.errorbar(x, s["values"], yerr=s["errors"], fmt="none", ecolor=col(s.get("color"), j), capsize=3, elinewidth=1)
        if all(isinstance(v, int) for v in (xv or [1])):
            ax.xaxis.set_major_locator(MaxNLocator(integer=True))
    elif kind == "scatter":
        for j, s in enumerate(series):
            px, py = [p[0] for p in s["points"]], [p[1] for p in s["points"]]
            c = col(s.get("color"), j)
            if s.get("hollow"):
                ax.scatter(px, py, label=s.get("name"), facecolors="none", edgecolors=c)
            else:
                ax.scatter(px, py, label=s.get("name"), color=c)
    else:
        raise ValueError(f'unknown chart type {kind!r}; use "bar", "line" or "scatter"')

    side, top = [], []   # 축 오른쪽 바깥과 위쪽에 쓸 기준선 이름
    for r in spec.get("refs", []):
        c = col(r.get("color"), 0) if r.get("color") else ref
        # "hidden": 그리되 보이지 않게 둔다. 장면에서 기준선을 한 단계에 하나씩 보일 때, 아직 나오지 않은 기준선이
        # 자리를 차지해 모든 단계의 축과 그림 칸이 같은 자리에 있게 한다
        a_ = 0 if r.get("hidden") else 1
        if isinstance(r.get("y"), list):
            a, b = r["y"]
            ax.axhspan(min(a, b), max(a, b), color=c, alpha=0.15 * a_, linewidth=0)
            if r.get("label"):
                side.append(((a + b) / 2, r["label"], c, a_))
        elif r.get("y") is not None:
            ax.axhline(r["y"], color=c, linestyle="--", linewidth=1, alpha=a_)
            if r.get("label"):
                side.append((r["y"], r["label"], c, a_))
        elif r.get("x") is not None:
            ax.axvline(r["x"], color=c, linestyle="--", linewidth=1, alpha=a_)
            if r.get("label"):
                top.append((r["x"], r["label"], c, a_))
        elif r.get("label"):
            # 값이 없는 기준선(미측정): 선 없이 이름만 축 오른쪽 아래에 쓴다
            side.append((None, r["label"], c, a_))

    if kind != "bar" and (xspec.get("min") is not None or xspec.get("max") is not None):
        ax.set_xlim(left=xspec.get("min"), right=xspec.get("max"))
    if yl.get("min") is not None or yl.get("max") is not None:
        ax.set_ylim(bottom=yl.get("min"), top=yl.get("max"))
    if kind == "scatter" and spec.get("diagonal"):
        lo = min(ax.get_xlim()[0], ax.get_ylim()[0])
        hi = max(ax.get_xlim()[1], ax.get_ylim()[1])
        ax.plot([lo, hi], [lo, hi], color=ref, linestyle="--", linewidth=1)
        ax.set_xlim(lo, hi)
        ax.set_ylim(lo, hi)
        side.append((hi, spec["diagonal"] if isinstance(spec["diagonal"], str) else "y = x", ref, 1))

    # 값이 가까운 기준선의 이름이 겹치지 않게, 이름 사이를 글자 높이의 1.2배 이상 벌린다(선은 제자리)
    gap = plt.rcParams["font.size"] * 1.2
    if len(side) > 1:
        fig.canvas.draw()   # 축 크기를 정한 뒤의 위치로 잰다
    bottom = ax.get_ylim()[0]
    side = [(bottom if y is None else y, *r_) for y, *r_ in side]
    pos = sorted(((ax.transData.transform((0, y))[1] * 72 / fig.dpi, k) for k, (y, *_r) in enumerate(side)))
    shift, last = [0.0] * len(side), None
    for pt, k in pos:
        want = pt if last is None else max(pt, last + gap)
        shift[k], last = want - pt, want
    for (y, label, c, a_), dy in zip(side, shift):
        ax.annotate(label, xy=(1, y), xycoords=("axes fraction", "data"), xytext=(4, dy), textcoords="offset points",
                    ha="left", va="center", color=c, alpha=a_, annotation_clip=False)
    for x, label, c, a_ in top:
        ax.annotate(label, xy=(x, 1), xycoords=("data", "axes fraction"), xytext=(0, 3), textcoords="offset points",
                    ha="center", va="bottom", color=c, alpha=a_, annotation_clip=False)

    ylabel = yl.get("label", "") + (f" ({yl['unit']})" if yl.get("unit") else "")
    if ylabel:
        # 세로 축 이름이 축 높이보다 길면 돌리지 않고 축 왼쪽 위에 가로로 쓴다
        if text_pt(ylabel, plt.rcParams["font.size"]) > size_in[1] * 72 * 0.6:
            ax.annotate(ylabel, xy=(0, 1), xycoords="axes fraction", xytext=(0, 18 if top else 6),
                        textcoords="offset points", ha="left", va="bottom")
        else:
            ax.set_ylabel(ylabel)
    if xlabel:
        ax.set_xlabel(xlabel)
    if len(series) > 1:
        if dark:
            # 장면: 범례를 축 위 한 줄에 고정한다. 단계마다 막대가 늘어도 자리가 바뀌지 않는다
            ax.legend(loc="lower left", bbox_to_anchor=(0, 1.02 if not top else 1.08), ncol=len(series), frameon=False,
                      borderaxespad=0, handlelength=1.2, columnspacing=1.4)
        else:
            ax.legend()
    if dark:
        for side_ in ("top", "right"):
            ax.spines[side_].set_visible(False)

    buf = io.StringIO()
    fig.savefig(buf, format="svg", metadata={"Date": None, "Creator": None})
    plt.close(fig)
    return buf.getvalue()


def to_inline(svg, prefix, h):
    svg = svg[svg.index("<svg"):]
    svg = re.sub(r"<metadata>.*?</metadata>\s*", "", svg, flags=re.S)
    # matplotlib의 <style>은 *{…} 규칙이라 HTML 안에서는 문서 전체에 걸린다. 템플릿 CSS가 .chart svg.mpl 안에만 같은 값을 준다
    svg = re.sub(r"<defs>\s*<style[^>]*>.*?</style>\s*</defs>\s*", "", svg, flags=re.S)
    svg = re.sub(r'<svg\b([^>]*?)\swidth="[^"]*"\s+height="[^"]*"', r"<svg\1", svg, count=1)
    svg = svg.replace("<svg ", f'<svg class="mpl" data-spec="{h}" role="img" ', 1)
    # 덱의 그래프마다 id가 겹치지 않게 앞에 그래프 번호를 붙인다
    svg = re.sub(r'(\bid="|href="#|url\(#)([^")]+)', lambda m: m.group(1) + prefix + m.group(2), svg)
    return re.sub(r">\s+<", "><", svg.strip())


def main():
    if len(sys.argv) != 2:
        print(__doc__)
        sys.exit(2)
    deck = pathlib.Path(sys.argv[1])
    src = deck.read_text(encoding="utf-8")
    charts = find_charts(src)
    if not charts:
        print("no charts")
        return
    ko = setup_matplotlib()
    boxes, note = measure(deck)
    if boxes is None or len(boxes) != len(charts):
        print(f"WARN chart sizes not measured ({note or f'{len(boxes)} boxes for {len(charts)} charts'}); "
              "drawing at matplotlib's default figure size", file=sys.stderr)
        boxes = None
    colors, parts, last, errors = deck_colors(src), [], 0, 0
    for i, (start, open_end, inner_end, spec_text, scene) in enumerate(charts):
        try:
            spec = json.loads(spec_text)
            if boxes:
                w, h, sw = boxes[i]
                k = PX_PER_IN * sw / 1600
                size = (max(w, 50) / k, max(h, 50) / k)
            else:
                size = (6.4, 4.8)
            svg = to_inline(draw(spec, size, colors, ko, dark=scene), f"g{i + 1}-", spec_hash(spec_text))
        except Exception as e:  # noqa: BLE001 — 그래프 하나의 오류로 나머지를 멈추지 않는다
            print(f"ERROR chart {i + 1}: {e}", file=sys.stderr)
            errors += 1
            continue
        parts += [src[last:open_end], svg]
        last = inner_end
        print(f"chart {i + 1}: {spec.get('type')} {size[0]:.2f} x {size[1]:.2f} in")
    parts.append(src[last:])
    deck.write_text("".join(parts), encoding="utf-8")
    print(f"drew {len(charts) - errors} of {len(charts)} charts into {deck}")
    sys.exit(1 if errors else 0)


if __name__ == "__main__":
    main()
