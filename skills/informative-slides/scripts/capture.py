#!/usr/bin/env python3
"""Capture every slide of an informative-slides deck as a PNG, each at its last step.

Usage: python3 capture.py <deck.html> <out_dir> [--width 1600] [--height 900]

Writes <out_dir>/slide-01.png, slide-02.png, ... and prints the paths. The reader review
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


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("deck")
    ap.add_argument("out_dir")
    ap.add_argument("--width", type=int, default=1600)
    ap.add_argument("--height", type=int, default=900)
    a = ap.parse_args()
    deck = pathlib.Path(a.deck).resolve()
    src = deck.read_text(encoding="utf-8")
    n = len(re.findall(r'<section\b[^>]*\bclass="[^"]*\bslide\b', src))
    if not n:
        sys.exit('no <section class="slide"> found')
    chrome = find_chrome()
    if not chrome:
        sys.exit("Chrome, Chromium or Edge is required")
    out = pathlib.Path(a.out_dir)
    out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as prof:
        for i in range(1, n + 1):
            png = out / f"slide-{i:02d}.png"
            # ?last opens the slide at its last step; the template turns motion off for it
            subprocess.run([chrome, "--headless=new", "--disable-gpu", "--hide-scrollbars", "--use-mock-keychain",
                            "--password-store=basic", f"--user-data-dir={prof}", f"--window-size={a.width},{a.height}",
                            "--virtual-time-budget=6000", f"--screenshot={png}", f"{deck.as_uri()}?last#{i}"],
                           capture_output=True, timeout=90)
            print(png if png.exists() else f"FAILED slide {i}")


if __name__ == "__main__":
    main()
