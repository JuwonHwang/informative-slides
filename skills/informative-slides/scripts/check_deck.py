#!/usr/bin/env python3
"""Check an informative-slides HTML deck.

Usage: python3 check_deck.py <deck.html> [--no-browser]

Per slide (<section class="slide">):
  - title exists, is a noun phrase (not a -다/-요/-니다 sentence), is not a generic label
  - every non-cover slide has a lead, and the lead is one sentence
  - word budget (어절) excluding the source line
  - numbers come with a .source line
  - every abbreviation / metric code / model name has its full name on the slide where it first appears in the deck
  - style (rules/document.md 10): colloquial endings and words, -습니다 outside the script, translationese patterns,
    in slide text, script notes and figure text
Per deck:
  - the summary slide (if any) has a .recap; cover and closing slides have the project name
  - the deck is written in one language: no lang="..." on text elements
  - no inline style on slide elements (design values come from assets/design/catalog.json)
  - every data-diagram has a <template id="diagram-..."> definition
  - method and overview slides (data-layout="method" / "overview"): one narration per figure step, 3 sentences / 45 words per step
  - figure text: every symbol (Q, Kᵀ, S₁₁) appears once with its full name somewhere in the deck
  - eyebrow positions: slides whose eyebrow is "<section> n/m" run 1..m with one m (2a/4, 2b/4 share a number);
    section dividers run 1..m; every "부록 n" a slide points to exists as an appendix slide
  - tables with four or more numeric cells (compared numbers belong in a chart)
  - every slide but the cover, the slide after it and section dividers has one .bridge (one line, one sentence: what the
    previous conclusion leaves open, requires or causes; no guiding words such as 먼저, 다음으로, ~를 본다), and every slide but the cover has an <aside class="notes"> script; bridges and messages print in order
  - every chart (.chart[data-chart]) holds the matplotlib SVG that scripts/render_charts.py drew from its current data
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
TOKEN = re.compile(r"(?<![A-Za-z0-9@/._|-])[A-Za-z][A-Za-z0-9@]{1,11}(?![A-Za-z0-9@._|-])")  # <|seg1|> 같은 특수 token 문자열은 약어가 아니다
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
    """Visible text in one language: elements marked with the other lang and the hidden script notes are skipped."""
    out = []
    for c in n.children:
        if isinstance(c, str):
            out.append(c)
        elif c.tag == "br":
            out.append("\n")
        elif not skip(c) and c.attrs.get("lang", lang) == lang and c.tag != "template" and "notes" not in c.cls:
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


# 문체(rules/document.md 10절): 구어체와 직역체. 목록에 있는 표현만 찾는다. 목록에 없는 문장은 읽어서 고친다
COLLOQ_END = re.compile(r"(?:[가-힣](?:어|아|해|에|예|세|네|군|지|데|래|대|게|까)요|죠|거든요?|잖아요?)(?=[.?!,]|\s|$)")
COLLOQ_WORD = re.compile(r"(?<![가-힣])(?:진짜|엄청|되게|근데|그니까|뭔가|아무튼)|(?<![가-힣])(?:좀|딱|확|쭉|막|뭐|이건|그건|이걸|그걸)(?![가-힣])")
FORMAL_END = re.compile(r"(?<!아)니다(?=[.?!,]|\s|$)|습니까")
TRANSLATIONESE = [
    (r"에 의해(?:서)?", "write the doer as the subject: \"A가 B를 ~한다\""),
    (r"(?:되어|보여|쓰여|읽혀|잊혀|바뀌어|나뉘어|놓여|닫혀|열려|불려|담겨|쌓여|덮여|뽑혀|섞여)(?:지|진|져)", "double passive; write \"~된다\", \"~보인다\", \"~쓰인다\""),
    (r"[을를] (?:가진다|갖는다|가지는|갖는|가진|가지고 있)", "write \"~가 있다\" or \"~인\""),
    (r"것이 가능", "write \"~할 수 있다\""),
    (r"중(?:의)? 하나(?:이다|다)(?![가-힣])", "say what it is directly"),
    (r"[을를] 통해(?:서)?", "write \"~로\" or \"~해서\""),
    (r"(?<![안밖위속앞뒤옆])에 있어서|하는 데 있어", "write \"~에서\" or \"~할 때\""),
    (r"로부터", "write \"~에서\" or \"~에게서\""),
    (r"에 기반(?:한|하여|해|을 둔)", "write \"~에 따른\" or \"~로 만든\""),
    (r"(?<![가-힣])(?:그녀|그들|이들|그것들)(?=[은는이가을를의에도]|\s|$)", "name the thing instead of the pronoun"),
]


def style_issues(t, i, issues, where, script=False):
    """구어체(대본은 -습니다만 허용)와 직역체 표현을 경고한다."""
    found = set()
    for m in COLLOQ_END.finditer(t):
        found.add(("colloquial ending", m.group(0), "write it in written style" + (" (-습니다 in the script)" if script else " (-다)")))
    for m in COLLOQ_WORD.finditer(t):
        found.add(("colloquial word", m.group(0), "remove it or write the exact amount or state"))
    if not script:
        for m in FORMAL_END.finditer(t):
            found.add(("polite ending", m.group(0), "slides use the written -다 ending; only the script uses -습니다"))
    for pat, fix in TRANSLATIONESE:
        for m in re.finditer(pat, t):
            found.add(("translationese", m.group(0), fix))
    for kind, x, fix in sorted(found):
        issues.append(("WARN", i, f'{where}{kind} "{x}"; {fix} (rules/document.md 10)'))


def abbr_issues(s, i, issues, deck_seen):
    """약어는 덱에서 처음 나오는 장에 풀네임을 한 번 쓴다(rules/document.md 9절). 그 뒤의 장은 약어만 써도 된다."""
    full = one_line(text(s))
    local_def = set()
    for n in walk(s):
        if n.tag == "dfn" or "defs" in n.cls:
            local_def.update(TOKEN.findall(text(n)))
    for m in TOKEN.finditer(full):
        t = m.group(0)
        if t in deck_seen or not is_abbr(t):
            continue
        deck_seen.add(t)
        before = full[max(0, m.start() - 14):m.start()]
        ok = t in local_def or re.match(r"\s*[(（]", full[m.end():]) or ("(" in before and ")" not in before.split("(")[-1])
        if not ok:
            issues.append(("WARN", i, f'"{t}" first appears here without its full name; write it once, e.g. "<full name> ({t})" or "{t} (<full name>)"'))


def scene_issues(s, i, issues, titles, leads_in_order):
    """장면 장(rules/scenes.md): 제목·메시지·연결 대신 단계마다 장면 문장(.statement) 하나. 문장은 두 줄 이내이다."""
    def on_set(v):
        out = set()
        for r in v.split(","):
            a, _, b = r.strip().partition("-")
            if a.strip().isdigit():
                out.update(range(int(a), int(b or a) + 1))
        return out
    n = 1
    for x in walk(s):
        a = x.attrs
        if a.get("data-steps") is not None:
            n = max(n, len(a["data-steps"].split(";")))
        for k in ("data-step", "data-only"):
            if (a.get(k) or "").isdigit():
                n = max(n, int(a[k]))
        if a.get("data-on"):
            n = max(n, *on_set(a["data-on"]))
    stm = [x for x in walk(s) if "statement" in x.cls]
    def shown(x, k):
        a = x.attrs
        if a.get("data-only"):
            return int(a["data-only"]) == k
        if a.get("data-on"):
            return k in on_set(a["data-on"])
        return int(a.get("data-step") or 1) <= k
    texts = []
    for k in range(1, n + 1):
        here = [x for x in stm if shown(x, k)]
        if len(here) != 1:
            issues.append(("ERROR", i, f'step {k} shows {len(here)} .statement elements; a scene shows exactly one sentence per step '
                                       f'(<p class="statement" data-only="{k}">)'))
        for x in here:
            t = one_line(text(x))
            texts.append(t)
            if len(re.findall(r"[.!?](?:\s|$)", t)) > 2:
                issues.append(("WARN", i, f"step {k} statement has more than two sentences; one step adds one thing"))
            u = sum(1 if "\uac00" <= ch <= "\ud7a3" else 0.55 for ch in t)
            if u > 76:
                issues.append(("WARN", i, f"step {k} statement is {u:.0f} width units (limit 76, two lines); split the step"))
    name = (s.attrs.get("data-title") or "").strip()
    if not name:
        issues.append(("ERROR", i, 'scene slide has no data-title; give the scene name (a noun phrase) for the slide list'))
    titles.append((i, "scene", name))
    leads_in_order.append((i, " / ".join(dict.fromkeys(texts))))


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
    issues, titles, leads_in_order, bridges = [], [], [], {}
    deck_seen = set()
    layout_of = lambda s: s.attrs.get("data-layout") or ("cover" if "cover" in s.cls else "divider" if "divider" in s.cls else "")
    covers = [i for i, s in enumerate(slides, 1) if layout_of(s) == "cover"]
    # 연결은 표지, 표지 바로 다음 장(프로젝트 소개), 절 구분 장을 뺀 모든 장에 둔다(rules/document.md 1절)
    # 장면 장은 연결 대신 단계마다의 장면 문장이 앞 단계에서 이어진다(rules/scenes.md)
    no_bridge = set(covers) | ({covers[0] + 1} if covers else {1}) | {i for i, s in enumerate(slides, 1) if layout_of(s) in ("divider", "scene")}

    for i, s in enumerate(slides, 1):
        layout = layout_of(s)
        br = [n for n in walk(s) if "bridge" in n.cls]
        bridges[i] = one_line(text(br[0])) if br else ""
        if i not in no_bridge:
            if not br or not bridges[i]:
                issues.append(("ERROR", i, 'no <p class="bridge">; write one line on why this slide follows the previous one (the first sentence of its script)'))
            elif len(br) > 1:
                issues.append(("ERROR", i, f"{len(br)} .bridge elements; a slide has one"))
            else:
                bt = bridges[i]
                if len(re.findall(r"[.!?](?:\s|$)", bt)) > 1:
                    issues.append(("WARN", i, "bridge has more than one sentence"))
                # 연결은 자료를 안내하는 말이 아니라 앞 장의 결론에서 생기는 내용을 쓴다(rules/document.md 1절)
                nav = re.findall(r"먼저|다음으로|마지막으로|이어서|(?:본다|보인다|살펴본다|정한다|확인한다|모은다)\.?$", bt)
                if nav:
                    issues.append(("WARN", i, f'bridge guides the reader ("{nav[0]}") instead of stating what the previous conclusion leaves open, requires or causes'))
                bu = sum(1 if "\uac00" <= ch <= "\ud7a3" else 0.55 for ch in bt)
                if bu > 60:
                    issues.append(("WARN", i, f"bridge is {bu:.0f} width units (limit 60, one line); shorten it to the previous conclusion and what this slide does"))
        if layout != "cover":
            notes = [n for n in walk(s) if n.tag == "aside" and "notes" in n.cls]
            # text()는 .notes 안으로 내려가지 않으므로 aside의 자식부터 읽는다
            if not notes or not one_line(text(notes[0])):
                issues.append(("ERROR", i, 'no <aside class="notes"> script; put the slide\'s script paragraph from the document there'))
        style_issues(one_line(text(s)), i, issues, "")
        for nt in [n for n in walk(s) if n.tag == "aside" and "notes" in n.cls]:
            style_issues(one_line(text(nt)), i, issues, "script: ", script=True)
        abbr_issues(s, i, issues, deck_seen)
        if layout == "scene":
            scene_issues(s, i, issues, titles, leads_in_order)
            continue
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
        body = text(s, lambda n: is_src(n) or is_narr(n) or "bridge" in n.cls)
        words = len(body.split())
        lim = WORDS.get(layout, WORDS["default"])
        if words > lim and layout not in ("cover", "divider"):
            issues.append(("WARN", i, f"{words} words (limit {lim}); split the slide"))
        has_source = any(is_src(n) and text(n) for n in walk(s))
        body_wo = text(s, lambda n: is_src(n) or "title" in n.cls or "eyebrow" in n.cls or n.tag == "svg")
        if layout not in ("cover", "closing", "divider") and re.search(r"\d", body_wo) and not has_source:
            issues.append(("WARN", i, "numbers on the slide but no .source"))

        full = one_line(text(s))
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

    # 원칙 2·7: 그림 안의 기호(Q, Kᵀ, S₁₁)는 덱에서 처음 나오는 곳(글이나 그림)에 풀네임을 한 번 쓴다("query 행렬 Q").
    sym = re.compile(r"(?<![A-Za-z0-9가-힣×°])([A-Z])[₀-₉ᵀ]*(?![A-Za-z0-9×])")
    clean_tex = lambda t: re.sub(r"\\[()]|\\(?:mathrm|text|top|tilde|hat|bar)|[{}^_]", " ", re.sub(r"<[^>]+>", "", t))
    fig_texts = {tid: [clean_tex(t) for t in re.findall(r'<text(?![^>]*lang="en")(?![^>]*class="letter")[^>]*>(.*?)</text>', body, re.S)]
                 for tid, body in re.findall(r'<template id="diagram-([^"]+)">(.*?)</template>', src, re.S)}
    deck_texts = [t for ts in fig_texts.values() for t in ts] + [clean_tex(one_line(text(s))) for s in slides]
    for tid, texts in fig_texts.items():
        style_issues(" ".join(texts), 0, issues, f"diagram-{tid}: ")
    for tid, texts in fig_texts.items():
        letters = sorted({m.group(1) for t in texts for m in sym.finditer(t)})
        for L in letters:
            named = any(re.search(r"[가-힣]{2,}[가-힣\s·]*\(?\s*" + L + r"(?![A-Za-z])", t) or
                        re.search(L + r"[₀-₉ᵀ]*\s*[(（][^)）]*[가-힣]{2,}", t) or
                        re.search(r"[(（]" + L + r"[)）]\s*[가-힣]", t) for t in deck_texts)
            if not named:
                issues.append(("WARN", 0, f'diagram-{tid}: symbol "{L}" never appears with its full name in the deck; write it once where it first appears, e.g. "<full name> {L}"'))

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

    # 그래프: render_charts.py가 data-chart로 그린 SVG(svg.mpl)가 있어야 보이고, 그린 뒤 데이터를 고쳤으면 다시 그린다
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
    from render_charts import SKIP, find_charts, spec_hash
    skip = [m.span() for m in SKIP.finditer(src)]
    starts = [m.start() for m in re.finditer(r'<section\b[^>]*\bclass="[^"]*\bslide\b', src) if not any(a <= m.start() < b for a, b in skip)]
    for start, _, inner_end, spec_text, _scene in find_charts(src):
        k = sum(1 for x in starts if x <= start)
        inner = src[src.find(">", start) + 1:inner_end]
        drawn = re.search(r'<svg class="mpl" data-spec="([0-9a-f]+)"', inner)
        if not drawn:
            issues.append(("ERROR", k, "chart is not drawn; run `uv run scripts/render_charts.py <deck.html>`"))
        elif drawn.group(1) != spec_hash(spec_text):
            issues.append(("ERROR", k, "chart data changed after it was drawn; run `uv run scripts/render_charts.py <deck.html>` again"))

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
    print("Bridges and messages in order (read these alone: each bridge should start from the previous message):")
    for i, m in leads_in_order:
        if bridges.get(i):
            print(f"  {i:>2}. → {bridges[i]}")
        if m:
            print(f"  {'' if bridges.get(i) else str(i) + '.':>3} {m}")
    print()
    order = {"ERROR": 0, "WARN": 1, "INFO": 2}
    for lvl, i, msg in sorted(issues, key=lambda x: (order[x[0]], x[1])):
        print(f"{lvl:5} {'slide ' + str(i) if i else 'deck'}: {msg}")
    n_err = sum(x[0] == "ERROR" for x in issues)
    print(f"\n{n_err} error(s), {sum(x[0] == 'WARN' for x in issues)} warning(s)")
    sys.exit(1 if n_err else 0)


if __name__ == "__main__":
    main()
