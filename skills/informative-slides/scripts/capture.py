#!/usr/bin/env python3
"""Capture every slide of an informative-slides deck as a PNG, each at its last step, or every step with --steps.

Usage: python3 capture.py <deck.html> <out_dir> [--steps] [--width 1600] [--height 900]

Writes <out_dir>/slide-01.png, slide-02.png, ... and prints the paths. With --steps a slide with steps gives
slide-02-step1.png, slide-02-step2.png, ... Scene slides (data-layout="scene") are always captured at every step: each
step has its own sentence and adds to the figure, so the last step alone hides what the earlier steps defined. The reader review
(SKILL.md, procedure B step 6) reads these images instead of the deck's HTML, so the reviewer
sees only what a reader sees. Chrome, Chromium or Edge is required; it runs with
--use-mock-keychain --password-store=basic so it never touches the system keychain.
"""
import argparse
import pathlib
import re
import subprocess
import sys
import tempfile

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from check_deck import find_chrome  # noqa: E402


def steps_of(sec, src):
    """Number of steps of a slide, as the template counts them: data-step, data-only, data-on and data-steps in the
    slide and in the figures (<template id="diagram-…">) it uses."""
    text = sec
    for name in re.findall(r'data-diagram="([^"]+)"', sec) + re.findall(r'data-detail="([^"]+)"', sec):
        m = re.search(r'<template id="diagram-' + re.escape(name) + r'">.*?</template>', src, re.S)
        text += m.group(0) if m else ""
    n = 1
    for v in re.findall(r'data-(?:step|only)="(\d+)"', text):
        n = max(n, int(v))
    for v in re.findall(r'data-on="([^"]+)"', text):
        n = max([n] + [int(x) for x in re.findall(r"\d+", v)])
    for v in re.findall(r'data-steps="([^"]*)"', text):
        n = max(n, len(v.split(";")))
    return n


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("deck")
    ap.add_argument("out_dir")
    ap.add_argument("--steps", action="store_true", help="capture every step of every slide")
    ap.add_argument("--width", type=int, default=1600)
    ap.add_argument("--height", type=int, default=900)
    a = ap.parse_args()
    deck = pathlib.Path(a.deck).resolve()
    src = deck.read_text(encoding="utf-8")
    secs = re.findall(r'<section\b[^>]*\bclass="[^"]*\bslide\b.*?</section>', src, re.S)
    n = len(secs)
    if not n:
        sys.exit('no <section class="slide"> found')
    chrome = find_chrome()
    if not chrome:
        sys.exit("Chrome, Chromium or Edge is required")
    out = pathlib.Path(a.out_dir)
    out.mkdir(parents=True, exist_ok=True)
    shots = []
    for i, sec in enumerate(secs, 1):
        scene = re.search(r'data-layout="scene"', sec[:300]) is not None
        k = steps_of(sec, src) if a.steps or scene else 1
        if k == 1:
            shots.append((out / f"slide-{i:02d}.png", f"?last#{i}"))
        else:
            shots += [(out / f"slide-{i:02d}-step{j}.png", f"?step={j}#{i}") for j in range(1, k + 1)]
    with tempfile.TemporaryDirectory() as prof:
        for png, q in shots:
            # ?last and ?step=k open the slide at that step; the template turns motion off for them
            subprocess.run([chrome, "--headless=new", "--disable-gpu", "--hide-scrollbars", "--use-mock-keychain",
                            "--password-store=basic", f"--user-data-dir={prof}", f"--window-size={a.width},{a.height}",
                            "--virtual-time-budget=6000", f"--screenshot={png}", f"{deck.as_uri()}{q}"],
                           capture_output=True, timeout=90)
            print(png if png.exists() else f"FAILED {png.name}")


if __name__ == "__main__":
    main()
