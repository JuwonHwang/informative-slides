#!/usr/bin/env python3
"""Check an informative-slides HTML deck.

Usage: python3 check_deck.py <deck.html> [--no-browser]

Per slide (<section class="slide">):
  - title exists, is a noun phrase (not a -다/-요/-니다 sentence), is not a generic label
  - every non-cover slide has a lead, and the lead is one sentence
  - word budget (어절) excluding the source line
  - numbers come with a .source line
  - every abbreviation / metric code / model name on the slide has its plain name on that slide
Per deck:
  - the summary slide (if any) has a .recap; cover and closing slides have the project name
  - the deck is written in one language: no lang="..." on text elements
  - no inline style on slide elements (design values come from assets/design/catalog.json)
  - every data-diagram has a <template id="diagram-..."> definition
  - method and overview slides (data-layout="method" / "overview"): one narration per figure step, 3 sentences / 45 words per step
  - figure text: every symbol (Q, Kᵀ, S₁₁) appears once with its plain name in the same figure
  - eyebrow positions: slides whose eyebrow is "<section> n/m" run 1..m with one m (2a/4, 2b/4 share a number);
    section dividers run 1..m; every "부록 n" a slide points to exists as an appendix slide
  - tables with four or more numeric cells (compared numbers belong in a chart)
  - prints the titles in order so the storyline can be read on its own
  - with Chrome/Chromium/Edge installed, renders ?check at every step and reports slides that overflow,
    diagram problems, figure text smaller than 1.0% of the slide width, and lines that wrap without <br>

Exit code 1 when any ERROR is found.
"""
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile
from html.parser import HTMLParser

VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr", "path", "rect", "circle", "line"}
GENERIC = {
    "overview", "introduction", "background", "agenda", "summary", "results", "conclusion", "next steps",
    "q&a", "appendix", "architecture", "status", "method", "analysis", "comparison", "problem",
    "개요", "소개", "배경", "목차", "요약", "결과", "결론", "향후 계획", "다음 단계", "질의응답", "부록", "구조",
    "현황", "문제", "문제점", "방법", "분석", "비교", "성능", "시스템 구조", "해결 방안",
}
COMMON = {
    "AI", "API", "URL", "PDF", "HTML", "CSS", "UI", "UX", "CEO", "CTO", "CFO", "IT", "ID", "OK", "PC", "USB",
    "KST", "UTC", "USD", "KRW", "EU", "US", "UK", "FAQ", "TBD", "GPU", "CPU", "IBM", "AWS", "MD",
}
WORDS = {"summary": 50, "default": 60}
TOKEN = re.compile(r"(?<![A-Za-z0-9@/._-])[A-Za-z][A-Za-z0-9@]{1,11}(?![A-Za-z0-9@._-])")
PLACEHOLDER = re.compile(r"\[(?:확인 필요|TBD|TODO)[^\]]*\]")


def is_abbr(t):
    if t in COMMON or re.fullmatch(r"[QH][1-4]", t):
        return False
    if re.fullmatch(r"(?=(?:.*[A-Z]){2})[A-Za-z0-9@]+", t):  # RAG, nDCG@10, MRR@5, DLQ
        return True
    return bool(re.fullmatch(r"[A-Za-z]{1,4}\d+(?:@\d+)?", t))  # A10, T4, p95, p99


class Node:
    def __init__(self, tag, attrs, parent):
        self.tag, self.attrs, self.parent, self.children = tag, dict(attrs), parent, []

    @property
    def cls(self):
        return set((self.attrs.get("class") or "").split())


class Builder(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.root = Node("root", {}, None)
        self.cur, self.skip = self.root, 0

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style"):
            self.skip += 1
            return
        n = Node(tag, attrs, self.cur)
        self.cur.children.append(n)
        if tag not in VOID:
            self.cur = n

    def handle_startendtag(self, tag, attrs):
        self.cur.children.append(Node(tag, attrs, self.cur))

    def handle_endtag(self, tag):
        if tag in ("script", "style"):
            self.skip = max(0, self.skip - 1)
            return
        n = self.cur
        while n is not self.root and n.tag != tag:
            n = n.parent
        if n is not self.root:
            self.cur = n.parent

    def handle_data(self, d):
        if not self.skip:
            self.cur.children.append(d)


def walk(n):
    for c in n.children:
        if isinstance(c, Node):
            yield c
            yield from walk(c)


def text(n, skip=lambda x: False, lang="ko"):
    """Visible text in one language: elements marked with the other lang are skipped."""
    out = []
    for c in n.children:
        if isinstance(c, str):
            out.append(c)
        elif c.tag == "br":
            out.append("\n")
        elif not skip(c) and c.attrs.get("lang", lang) == lang and c.tag != "template":
            out.append(" " + text(c, skip, lang) + " ")
    return re.sub(r"[ \t]+", " ", "".join(out)).strip()


def one_line(s):
    return re.sub(r"\s+", " ", s).strip()


def hangul_ratio(s):
    letters = [ch for ch in s if ch.isalpha()]
    return sum("가" <= ch <= "힣" for ch in letters) / len(letters) if letters else 0


def find_chrome():
    cands = [os.environ.get("CHROME"),
             "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
             "/Applications/Chromium.app/Contents/MacOS/Chromium",
             "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
             shutil.which("google-chrome"), shutil.which("google-chrome-stable"),
             shutil.which("chromium"), shutil.which("chromium-browser"), shutil.which("msedge")]
    return next((c for c in cands if c and os.path.exists(c)), None)


def browser_overflow(path):
    chrome = find_chrome()
    if not chrome:
        return None, "no Chrome/Chromium/Edge found; open the deck with ?check in a browser instead"
    res = []
    for lang in ("",):
        url = pathlib.Path(path).resolve().as_uri() + "?check"
        with tempfile.TemporaryDirectory() as prof:
            try:
                out = subprocess.run([chrome, "--headless=new", "--disable-gpu", "--use-mock-keychain", "--password-store=basic", f"--user-data-dir={prof}",
                                      "--window-size=1600,900", "--virtual-time-budget=8000", "--dump-dom", url],
                                     capture_output=True, text=True, timeout=90).stdout
            except (subprocess.TimeoutExpired, OSError) as e:
                return None, f"browser check failed: {e}"
        m = re.search(r'data-overflow="([^"]*)"', out)
        if not m:
            return None, "browser check produced no result; open the deck with ?check in a browser instead"
        if m.group(1) != "none":
            res += [(int(x), lang, "content overflows the slide; split the slide or shorten text") for x in m.group(1).split(",")]
        d = re.search(r'data-diagram="([^"]*)"', out)
        if d and d.group(1) not in ("none", ""):
            import html as _html
            names = {"text-out": "diagram: text outside its box", "text-overlap": "diagram: texts overlap",
                     "label-on-box": "diagram: label overlaps another box",
                     "edge-cross": "diagram: arrow crosses a box it does not connect", "text-on-edge": "diagram: label covered by an arrow line or head; move the label off the arrow", "short-edge": "diagram: arrow shorter than twice its head, so only the head shows; lengthen the arrow or move the boxes apart", "out-of-figure": "diagram: element outside the figure",
                     "small-text": "diagram: text smaller than 1.0% of the slide width (shown size first); enlarge the font, shorten the text or split the figure",
                     "wrap": "line breaks where there is no <br>; break it at a meaning boundary yourself, shorten it, or split the slide"}
            for item in _html.unescape(d.group(1)).split(";"):
                parts = item.split("|", 2)
                if len(parts) == 3 and parts[0].isdigit():
                    res.append((int(parts[0]), lang, f'{names.get(parts[1], parts[1])}: "{parts[2]}"'))
    return res, None


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    if len(args) != 1:
        print(__doc__)
        sys.exit(2)
    path = args[0]
    src = pathlib.Path(path).read_text(encoding="utf-8")
    b = Builder()
    b.feed(src)
    slides = [n for n in walk(b.root) if n.tag == "section" and "slide" in n.cls]
    if not slides:
        print('ERROR: no <section class="slide"> found')
        sys.exit(1)
    issues, titles, leads_in_order = [], [], []

    for i, s in enumerate(slides, 1):
        layout = s.attrs.get("data-layout") or ("cover" if "cover" in s.cls else "divider" if "divider" in s.cls else "")
        t_el = next((n for n in walk(s) if "title" in n.cls), None)
        title = one_line(text(t_el)) if t_el else ""
        titles.append((i, layout, title))
        lead_el = next((n for n in walk(s) if "lead" in n.cls), None)
        leads_in_order.append((i, one_line(text(lead_el)) if lead_el else ""))
        if not title:
            issues.append(("ERROR", i, "no .title"))
        else:
            core = re.sub(r"^[^:：]{1,12}[:：]\s*", "", title).strip().lower()
            if title.lower() in GENERIC or core in GENERIC:
                issues.append(("ERROR", i, f'generic title "{title}"; name the object, aspect and scope'))
            if hangul_ratio(title) > 0.3 and re.search(r"(다|요|니다)[.!]?$", title):
                issues.append(("ERROR", i, f'sentence title "{title}"; use a noun phrase and put the sentence in .lead'))
            units = sum(1 if "\uac00" <= ch <= "\ud7a3" else 0.55 for ch in title)
            lim_u = 26 if layout == "cover" else 40
            if units > lim_u and "\n" not in text(t_el):
                issues.append(("WARN", i, f"title is {units:.0f} width units (Hangul 1, other 0.55; limit {lim_u}); move detail to the subtitle or break with <br>"))

        if layout not in ("cover", "divider"):
            leads = [n for n in walk(s) if "lead" in n.cls]
            if layout != "summary" and len(leads) != 1:
                issues.append(("ERROR", i, f"{len(leads)} .lead elements; a slide has exactly one message sentence"))
            for n in leads:
                lt = text(n)
                if len(re.findall(r"[.!?](?:\s|$)", lt)) > 1:
                    issues.append(("WARN", i, "lead has more than one sentence; keep one message per slide"))
                if lt.count("\n") > 1:
                    issues.append(("WARN", i, "lead runs past two lines"))
                # 메시지는 값이 아니라 값이 뜻하는 것을 쓴다(rules/document.md 1절). 값과 조건을 나열한 메시지를 찾는다
                vals = re.findall(r"\d+\.\d+|\d[\d,]*\s*%|±", lt)
                if len(vals) >= 2 or lt.count("(") >= 2:
                    issues.append(("WARN", i, f"lead repeats {len(vals)} values and {lt.count('(')} parentheses; the chart shows the values, so say what they mean without numbers and put conditions in the title, axis or caption"))
        if layout == "summary":
            for n in walk(s):
                if n.tag == "li" or "recap" in n.cls:
                    for line in text(n).split("\n"):
                        if sum("\uac00" <= ch <= "\ud7a3" for ch in line) > 30:
                            issues.append(("WARN", i, f'summary line too long: "{one_line(line)[:30]}…"; use a short phrase (30 Hangul max)'))
        if layout == "summary" and not any("recap" in n.cls or "chart" in n.cls or "figure" in n.cls for n in walk(s)):
            issues.append(("WARN", i, "summary has neither a result chart or figure nor a .recap (purpose, problem, answer)"))

        is_src = lambda n: "source" in n.cls
        # 방법 설명 장: 단계 설명(.narration)은 분량을 따로 센다(원칙 8)
        is_narr = lambda n: "narration" in n.cls
        if layout in ("method", "overview", "concept", "problem"):
            figs = [n for n in walk(s) if "data-steps" in n.attrs]
            narr = [n for n in walk(s) if "data-only" in n.attrs]
            if not figs:
                issues.append(("WARN", i, 'method slide has no figure with data-steps; highlight the part each step explains'))
            if not narr:
                issues.append(("WARN", i, 'method slide has no .narration <p data-only="k">; write 2-3 sentences per step'))
            n_fig = max((len(f.attrs["data-steps"].split(";")) for f in figs), default=0)
            n_narr = len({n.attrs["data-only"] for n in narr})
            if figs and narr and n_fig != n_narr:
                issues.append(("WARN", i, f"figure has {n_fig} steps but the narration has {n_narr}; write one narration per step"))
            for n in narr:
                nt = text(n, lambda x: "step-name" in x.cls)
                sents = len(re.findall(r"[.!?](?:\s|$)", nt))
                w = len(nt.split())
                if sents > 3 or w > 45:
                    issues.append(("WARN", i, f'step {n.attrs["data-only"]} narration has {sents} sentences, {w} words (limit 3 sentences, 45 words); split the step'))
                if not any("step-name" in x.cls for x in walk(n)):
                    issues.append(("WARN", i, f'step {n.attrs["data-only"]} narration has no .step-name label'))
        body = text(s, lambda n: is_src(n) or is_narr(n))
        words = len(body.split())
        lim = WORDS.get(layout, WORDS["default"])
        if words > lim and layout not in ("cover", "divider"):
            issues.append(("WARN", i, f"{words} words (limit {lim}); split the slide"))
        has_source = any(is_src(n) and text(n) for n in walk(s))
        body_wo = text(s, lambda n: is_src(n) or "title" in n.cls or "eyebrow" in n.cls or n.tag == "svg")
        if layout not in ("cover", "closing", "divider") and re.search(r"\d", body_wo) and not has_source:
            issues.append(("WARN", i, "numbers on the slide but no .source"))

        full = one_line(text(s))
        local_def = set()
        for n in walk(s):
            if n.tag == "dfn" or "defs" in n.cls:
                local_def.update(TOKEN.findall(text(n)))
        seen = set()
        for m in TOKEN.finditer(full):
            t = m.group(0)
            if t in seen or not is_abbr(t):
                continue
            seen.add(t)
            before = full[max(0, m.start() - 14):m.start()]
            ok = t in local_def or re.match(r"\s*[(（]", full[m.end():]) or ("(" in before and ")" not in before.split("(")[-1])
            if not ok:
                issues.append(("WARN", i, f'"{t}" without its plain name on this slide; write "쉬운 이름 ({t})"'))
        # 원칙 2: 원자료 기호(B안, 1안, 시나리오 C)는 그 장에서 내용 이름과 함께 써야 한다. 지시어로 다른 내용을 가리키지 않는다.
        for lab in sorted(set(re.findall(r"(?:[A-Z]|[0-9]+)안|시나리오 [A-Z0-9](?![0-9가-힣])", full))):
            if not re.search(r"[(（]\s*" + re.escape(lab) + r"\s*[)）]", full):
                issues.append(("WARN", i, f'"{lab}" used as a name; write what it is with the label in parentheses, e.g. "메시지 큐 방식({lab})"'))
        demo = re.findall(r"(?:^|\s)(해당|위의|앞서|전자|후자|이것|그것|이 방식|그 방식|이 문제|그 문제|이 안|그 안)(?=\s|$|[,.)])", full)
        for d in sorted(set(demo)):
            issues.append(("WARN", i, f'demonstrative "{d}" points outside the sentence; name the thing instead'))
        # 원칙 3: 의인화. 사람이 아닌 대상이 말하거나 보여 주는 것처럼 쓴 표현
        for pm in sorted(set(re.findall(r"((?:말해|보여|알려|증명해)\s?(?:준다|주는|주고|주며|줌)|이야기한다|알아서)", full))):
            issues.append(("WARN", i, f'personification "{pm}"; write what actually happens or who does it'))
        if re.search(r"결론\s*\d|결론\s*[:：]|결론 요약", full):
            issues.append(("WARN", i, 'the word "결론" used as a label; name the content instead (요약 항목은 번호만)'))
        for ph in PLACEHOLDER.findall(full):
            issues.append(("INFO", i, f"placeholder to fill: {ph}"))

    # 머리표의 절 안 위치(rules/slides.md 1절): "<절 이름> n/m"이면 같은 절 이름의 장들이 1, 2, …, m으로 이어지고 m이 모두 같아야 한다.
    # 선택지 패널과 장단점 표처럼 두 장을 한 번호로 세는 장은 2a/4, 2b/4로 쓴다. 부록은 절 이름(부록)이 다르므로 본문과 따로 센다.
    groups, bare = {}, {}
    for i, s in enumerate(slides, 1):
        e = next((n for n in walk(s) if "eyebrow" in n.cls), None)
        if not e:
            continue
        et = one_line(text(e))
        m = re.fullmatch(r"(.+?)\s+(\d+)([a-z]?)\s*/\s*(\d+)", et)
        if m:
            groups.setdefault(m.group(1).strip(), []).append((i, int(m.group(2)), m.group(3), int(m.group(4))))
        elif et:
            bare.setdefault(et, []).append(i)
    for name, items in groups.items():
        where = ", ".join(str(i) for i, *_ in items)
        totals = sorted({t for *_, t in items})
        if len(totals) > 1:
            issues.append(("ERROR", items[0][0], f'eyebrow "{name}": section sizes differ ({" vs ".join(map(str, totals))}) on slides {where}; recount the section'))
        prev, prev_letter, broken = 0, "", []
        for i, n, letter, _ in items:
            if n == prev and letter and prev_letter and letter > prev_letter:
                prev_letter = letter
                continue
            if n != prev + 1:
                broken.append(f"slide {i} is {n}{letter} after {prev}{prev_letter}")
            prev, prev_letter = n, letter
        if prev != max(totals):
            broken.append(f"ends at {prev} of {max(totals)}")
        if broken:
            issues.append(("ERROR", items[0][0], f'eyebrow "{name}" positions do not run 1..{max(totals)} (slides {where}): {"; ".join(broken)}'))
        if name in bare:
            issues.append(("ERROR", bare[name][0], f'eyebrow "{name}" has no n/{max(totals)} on slides {", ".join(map(str, bare[name]))} while other slides of the section are numbered'))
    for name, idx in bare.items():
        if len(idx) > 1 and name not in groups:
            issues.append(("WARN", idx[0], f'eyebrow "{name}" on slides {", ".join(map(str, idx))} without the position; write "{name} n/{len(idx)}"'))
    # 절 구분 장의 번호(.kicker "2절 / 4")도 1..m으로 이어지고 m이 같아야 한다. 번호가 없는 절 구분 장(부록)은 세지 않는다
    kick = []
    for i, s in enumerate(slides, 1):
        k = next((n for n in walk(s) if "kicker" in n.cls), None)
        km = re.search(r"(\d+)\D*/\s*(\d+)", one_line(text(k))) if k else None
        if km:
            kick.append((i, int(km.group(1)), int(km.group(2))))
    if kick:
        tot = {t for *_, t in kick}
        if len(tot) > 1 or [n for _, n, _ in kick] != list(range(1, len(kick) + 1)) or len(kick) != max(tot):
            issues.append(("ERROR", kick[0][0], "section dividers are numbered " + ", ".join(f"{n}/{t} (slide {i})" for i, n, t in kick) + "; number them 1..m with the same m"))
    # 본문 장이 가리키는 부록 장(출처의 "부록 2")이 덱에 있어야 한다
    is_app = lambda t: t.lower().startswith(("부록", "appendix"))
    appendix = {n for name, items in groups.items() if is_app(name) for _, n, _, _ in items}
    for i, s in enumerate(slides, 1):
        e = next((n for n in walk(s) if "eyebrow" in n.cls), None)
        if e and is_app(one_line(text(e))):
            continue
        for ref in sorted(set(re.findall(r"(?:부록|appendix)\s*(\d+)", one_line(text(s)), re.I))):
            if int(ref) not in appendix:
                issues.append(("ERROR", i, f'points to 부록 {ref}, but no slide has the eyebrow "부록 {ref}/m"'))
    # 두 값 이상을 비교하는 수치 표는 그래프로 그린다(rules/slides.md 5절). 표는 목록 자체가 내용일 때만 쓴다
    numcell = re.compile(r"[-+±]?\d[\d,.]*\s*(?:%|ms|s|초|분|개|건|회|배|pt|GB|MB)?")
    for i, s in enumerate(slides, 1):
        for t in (n for n in walk(s) if n.tag == "table"):
            cells = [c for c in walk(t) if c.tag == "td"]
            nums = [c for c in cells if "num" in c.cls or numcell.fullmatch(one_line(text(c)))]
            if len(nums) >= 4:
                issues.append(("WARN", i, f"table with {len(nums)} numeric cells; numbers that are compared go in a chart (bar, line, scatter) with the baseline. Keep the table only when the list itself is the content"))

    layouts = [t[1] for t in titles]
    # 장의 순서와 구성은 문서(rules/document.md)가 정한다. 여기서는 순서를 검사하지 않는다
    # 디자인 값(rules/slides.md 5절)은 장에 쓰지 않는다. 생김새는 디자인 카탈로그가 템플릿 CSS에 넣는다
    for i, s_ in enumerate(slides, 1):
        styled = [n for n in walk(s_) if "style" in n.attrs and n.tag in ("section", "div", "ul", "p", "table", "h2")]
        if "style" in s_.attrs or styled:
            issues.append(("WARN", i, "inline style on the slide; design values come from the design catalog (assets/design/catalog.json), not the slide"))

    if not re.search(r'<html[^>]*style="[^"]*--project:\s*#[0-9a-fA-F]{6}', src):
        issues.append(("WARN", 0, '<html> has no style="--project:#RRGGBB"; run scripts/project_identity.py and set the project color'))
    for i, (_, layout, _) in enumerate(titles, 1):
        if layout in ("cover", "closing") and not any("project" in n.cls for n in walk(slides[i - 1])):
            issues.append(("WARN", i, f'{layout} slide has no .project (project name)'))
        if layout == "cover" and not any("summary" in n.cls for n in walk(slides[i - 1])):
            issues.append(("WARN", i, 'cover has no .summary (one line saying what the project is)'))
    if not re.search(r'<html[^>]*data-ratio="\d+(?:\.\d+)?:\d+(?:\.\d+)?"', src):
        issues.append(("WARN", 0, '<html> has no data-ratio="W:H"; the template sets the slide and PDF page ratio from it'))
    body_html = src[src.find("<body"):]
    # 덱은 언어 하나로 쓴다(rules/slides.md 8절). 글자에 lang 속성을 붙이면 언어를 섞은 것이다
    n_lang = len(re.findall(r'<(?:span|text|p|div|li|td|th)\b[^>]*\blang="', body_html))
    if n_lang:
        issues.append(("WARN", 0, f'{n_lang} text elements carry lang="..."; write the deck in one language without per-element lang'))
    used = set(re.findall(r'data-(?:diagram|detail)="([^"]+)"', src))
    defined = set(re.findall(r'<template id="diagram-([^"]+)"', src))
    for d in sorted(used - defined):
        issues.append(("ERROR", 0, f'data-diagram="{d}" has no <template id="diagram-{d}">'))

    # 원칙 2·7: 그림 안의 기호(Q, Kᵀ, S₁₁)는 그림마다 한 번은 내용 이름과 함께 쓴다("질문 행렬 Q").
    sym = re.compile(r"(?<![A-Za-z0-9가-힣×°])([A-Z])[₀-₉ᵀ]*(?![A-Za-z0-9×])")
    for tid, body in re.findall(r'<template id="diagram-([^"]+)">(.*?)</template>', src, re.S):
        texts = [re.sub(r"\\[()]|\\(?:mathrm|text|top|tilde|hat|bar)|[{}^_]", " ", re.sub(r"<[^>]+>", "", t))
                 for t in re.findall(r'<text(?![^>]*lang="en")[^>]*>(.*?)</text>', body, re.S)]
        letters = sorted({m.group(1) for t in texts for m in sym.finditer(t)})
        for L in letters:
            named = any(re.search(r"[가-힣]{2,}[가-힣\s·]*\(?\s*" + L + r"(?![A-Za-z])", t) or
                        re.search(L + r"[₀-₉ᵀ]*\s*[(（][^)）]*[가-힣]{2,}", t) for t in texts)
            if not named:
                issues.append(("WARN", 0, f'diagram-{tid}: symbol "{L}" has no plain name in the figure; write it once with its name, e.g. "<내용 이름> {L}"'))

    # 수식 표기: 유니코드 첨자 글자는 덱 글꼴에 없어 다른 글꼴로 그려지고 간격이 벌어진다. \( K_j^{\top} \)로 쓴다
    body_src = re.sub(r"<script.*?</script>|<style.*?</style>", "", src, flags=re.S)
    uni = sorted(set(re.findall(r"[\u2080-\u209C\u1D2C-\u1D6A\u2C7C\u2070\u2071\u2074-\u207F]", body_src)))
    if uni:
        issues.append(("WARN", 0, f'Unicode sub/superscript letters {" ".join(uni)}; write math as \\( K_j^{{\\top}} \\) instead (they fall back to another font and leave gaps)'))

    # 수식 렌더러: \( … \)가 있으면 MathJax가 덱 안에 있어야 그려진다(scripts/embed_math.py)
    if "\\(" in body_src:
        lib = re.search(r'<script id="mathjax-lib">(.*?)</script>', src, re.S)
        if not lib:
            issues.append(("ERROR", 0, 'formulas \\( … \\) found but no <script id="mathjax-lib">; copy the current assets/template.html'))
        elif len(lib.group(1)) < 100000:
            issues.append(("ERROR", 0, "formulas \\( … \\) found but MathJax is not embedded; run scripts/embed_math.py <deck.html>"))

    if "--no-browser" not in sys.argv:
        over, note = browser_overflow(path)
        if over is None:
            issues.append(("INFO", 0, note))
        for i, lang, msg in over or []:
            issues.append(("ERROR", i, f"{msg} ({lang})" if lang else msg))

    print(f"Deck: {path}  ({len(slides)} slides)\n")
    print("Titles in order (read these alone: they should state the whole argument):")
    for i, layout, t in titles:
        print(f"  {i:>2}. [{layout or '-'}] {t}")
    print()
    print("Messages in order (read these alone: each should answer the question the previous one leaves):")
    for i, m in leads_in_order:
        if m:
            print(f"  {i:>2}. {m}")
    print()
    order = {"ERROR": 0, "WARN": 1, "INFO": 2}
    for lvl, i, msg in sorted(issues, key=lambda x: (order[x[0]], x[1])):
        print(f"{lvl:5} {'slide ' + str(i) if i else 'deck'}: {msg}")
    n_err = sum(x[0] == "ERROR" for x in issues)
    print(f"\n{n_err} error(s), {sum(x[0] == 'WARN' for x in issues)} warning(s)")
    sys.exit(1 if n_err else 0)


if __name__ == "__main__":
    main()
