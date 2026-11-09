#!/usr/bin/env python3
"""Inline the diagram SVGs into page_template.html at <!--SVG:slug--> markers -> index.html.
Rebuild:  python3 docs/explainer/diagrams/make_diagrams.py && python3 docs/explainer/build_page.py"""
import re
from pathlib import Path

here = Path(__file__).parent
html = (here / "page_template.html").read_text()


def inline(m):
    svg = (here / "diagrams" / f"{m.group(1)}.svg").read_text().strip()
    svg = re.sub(r'\s(width|height)="\d+"', "", svg, count=2)          # scale with the container
    return svg


out = re.sub(r"<!--SVG:([a-z0-9-]+)-->", inline, html)
(here / "index.html").write_text(out)
print(f"wrote index.html ({len(out) // 1024} KB)")
