#!/usr/bin/env python3
"""Owler logo: a symmetric owl head made of knowledge-graph nodes and edges. Zarb palette. Writes SVGs next to this file.
Run: python3 assets/brand/make_logo.py   (PNG exports: see README in this folder)"""
from pathlib import Path

HERE = Path(__file__).parent
BG, CYAN, AMBER = "#0F172A", "#06B6D4", "#F59E0B"
CX = 256


def mirror(p):
    return (2 * CX - p[0], p[1])


# left-half nodes (the right half is mirrored)
N = {
    "ear": (136, 84), "inner": (204, 140), "top": (256, 128), "cheek": (88, 236),
    "low": (148, 388), "chin": (256, 452), "brow": (170, 170), "bt": (256, 292), "bb": (256, 344),
}
EYE = (186, 248)  # left eye centre


def pts(name):
    return N[name], mirror(N[name])


def line(a, b, col=CYAN, w=3):
    return f'<line x1="{a[0]}" y1="{a[1]}" x2="{b[0]}" y2="{b[1]}" stroke="{col}" stroke-width="{w}" stroke-linecap="round"/>'


def build(with_bg: bool) -> str:
    L, R = dict(N), {k: mirror(v) for k, v in N.items()}
    top, chin, bt, bb = N["top"], N["chin"], N["bt"], N["bb"]
    eyes = {id(L): EYE, id(R): mirror(EYE)}
    outline, web = [], []                       # silhouette lines are heavy, the internal web is light
    for side in (L, R):
        outline += [(side["ear"], side["inner"]), (side["inner"], top), (side["ear"], side["cheek"]),
                    (side["cheek"], side["low"]), (side["low"], chin)]
        eye = eyes[id(side)]
        web += [(side["inner"], eye), (side["cheek"], eye), (side["low"], bt), (eye, bt)]
    web += [(EYE, mirror(EYE)), (bt, bb), (bb, chin)]
    out = ['<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 512 512" role="img" aria-labelledby="owler-logo-title owler-logo-desc">',
           '<title id="owler-logo-title">Owler logo</title>',
           '<desc id="owler-logo-desc">A symmetric owl head built from interconnected knowledge-graph nodes and thin edges, with two concentric amber eyes.</desc>']
    if with_bg:
        out.append(f'<rect width="512" height="512" rx="96" fill="{BG}"/>')
    out.append('<g fill="none">')
    for a, b in web:
        out.append(line(a, b, CYAN, 2))
    for a, b in outline:
        out.append(line(a, b, CYAN, 5))
    for ex, ey in (EYE, mirror(EYE)):            # eyes: concentric amber rings
        out.append(f'<circle cx="{ex}" cy="{ey}" r="54" fill="{BG if with_bg else "none"}" stroke="{AMBER}" stroke-width="5"/>')
        out.append(f'<circle cx="{ex}" cy="{ey}" r="36" stroke="{AMBER}" stroke-width="3"/>')
        out.append(f'<circle cx="{ex}" cy="{ey}" r="19" stroke="{AMBER}" stroke-width="2.5"/>')
        out.append(f'<circle cx="{ex}" cy="{ey}" r="7" fill="{AMBER}" stroke="none"/>')
    fill = BG if with_bg else "#FFFFFF"
    for side in (L, R):                          # outline nodes (the forehead keeps only ear, inner, top)
        for k in ("ear", "inner", "cheek", "low"):
            x, y = side[k]
            out.append(f'<circle cx="{x}" cy="{y}" r="9" fill="{fill}" stroke="{CYAN}" stroke-width="3.5"/>')
    for x, y in (top, chin, bb):
        out.append(f'<circle cx="{x}" cy="{y}" r="9" fill="{fill}" stroke="{CYAN}" stroke-width="3.5"/>')
    out.append(f'<circle cx="{bt[0]}" cy="{bt[1]}" r="14" fill="{CYAN}" stroke="{fill}" stroke-width="3"/>')   # anchor node
    out.append(f'<circle cx="{bt[0]}" cy="{bt[1]}" r="5" fill="{BG if with_bg else "#0F172A"}"/>')
    out.append("</g></svg>\n")
    return "\n".join(out)


(HERE / "owler-logo.svg").write_text(build(True))
(HERE / "owler-mark.svg").write_text(build(False))
print("ok")
