#!/usr/bin/env python3
"""Generates the Owler explainer diagrams (Zarb skin, light). Run: python3 make_diagrams.py  -> writes *.svg here."""
from html import escape
from pathlib import Path

HERE = Path(__file__).parent
PAPER, INK, MUTED, SOFT = "#F8FAFC", "#0F172A", "#64748B", "#94A3B8"
CYAN, CYAN_T, LINK, AMBER = "#06B6D4", "rgba(6,182,212,0.10)", "#0E7490", "#F59E0B"
SANS = "'Inter', 'Helvetica Neue', Arial, sans-serif"
MONO = "'Fira Code', 'JetBrains Mono', Menlo, monospace"

KINDS = {  # fill, stroke, dash
    "step": ("#FFFFFF", INK, None),
    "focal": (CYAN_T, CYAN, None),
    "store": ("rgba(15,23,42,0.05)", MUTED, None),
    "ext": ("rgba(15,23,42,0.03)", "rgba(15,23,42,0.30)", None),
    "opt": ("rgba(15,23,42,0.02)", "rgba(15,23,42,0.30)", "4,3"),
    "warn": ("rgba(245,158,11,0.10)", AMBER, "4,3"),
}


class Svg:
    def __init__(self, slug, w, h, title, desc):
        self.slug, self.w, self.h, self.title, self.desc = slug, w, h, title, desc
        self.zones, self.lines, self.boxes, self.labels, self.extra = [], [], [], [], []

    def zone(self, x, y, w, h, label):
        lw = len(label) * 5.4 + 12
        self.zones.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="8" fill="rgba(15,23,42,0.02)" stroke="rgba(15,23,42,0.10)" stroke-width="0.8"/>'
                          f'<rect x="{x + 12}" y="{y + 4}" width="{lw:.0f}" height="12" rx="2" fill="{PAPER}"/>'
                          f'<text x="{x + 18}" y="{y + 13}" fill="{MUTED}" font-size="8" font-family="{MONO}" letter-spacing="0.1em">{label}</text>')

    def node(self, x, y, w, h, name, subs=(), kind="step", tag=None):
        fill, stroke, dash = KINDS[kind]
        d = f' stroke-dasharray="{dash}"' if dash else ""
        name, subs = escape(name), [escape(t) for t in subs]
        cx = x + w / 2
        n = len(subs)
        ty = y + h / 2 + 4 - n * 6 + (4 if tag else 0)
        s = [f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="8" fill="{PAPER}"/>',
             f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="8" fill="{fill}" stroke="{stroke}" stroke-width="1"{d}/>']
        if tag:
            s.append(f'<text x="{cx}" y="{y + 14}" fill="{MUTED}" font-size="8" font-family="{MONO}" text-anchor="middle" letter-spacing="0.1em">{tag}</text>')
        s.append(f'<text x="{cx}" y="{ty:.0f}" fill="{INK}" font-size="12" font-weight="700" font-family="{SANS}" text-anchor="middle">{name}</text>')
        for i, t in enumerate(subs):
            s.append(f'<text x="{cx}" y="{ty + 14 + i * 12:.0f}" fill="{MUTED}" font-size="8" font-family="{MONO}" text-anchor="middle">{t}</text>')
        self.boxes.append("".join(s))

    def arrow(self, d, kind="default", dash=False):
        col = {"default": MUTED, "accent": CYAN, "warn": AMBER}[kind]
        mk = {"default": "arrow", "accent": "arrow-accent", "warn": "arrow-warn"}[kind]
        da = ' stroke-dasharray="4,3"' if dash else ""
        self.lines.append(f'<path d="{d}" fill="none" stroke="{col}" stroke-width="1.2"{da} marker-end="url(#{self.slug}-{mk})"/>')

    def label(self, cx, line_y, text):
        """Label above a horizontal segment with an 8px gap between the mask and the stroke."""
        w = len(text) * 5.2 + 12
        self.labels.append(f'<rect x="{cx - w / 2:.0f}" y="{line_y - 20}" width="{w:.0f}" height="12" rx="2" fill="{PAPER}"/>'
                           f'<text x="{cx}" y="{line_y - 11}" fill="{MUTED}" font-size="8" font-family="{MONO}" text-anchor="middle" letter-spacing="0.06em">{text}</text>')

    def vlabel(self, x, cy, text, side="right"):
        w = len(text) * 5.2 + 12
        lx = x + 8 if side == "right" else x - 8 - w
        self.labels.append(f'<rect x="{lx:.0f}" y="{cy - 6}" width="{w:.0f}" height="12" rx="2" fill="{PAPER}"/>'
                           f'<text x="{lx + w / 2:.0f}" y="{cy + 3}" fill="{MUTED}" font-size="8" font-family="{MONO}" text-anchor="middle" letter-spacing="0.06em">{text}</text>')

    def text(self, x, y, s, size=12, color=INK, weight=500, anchor="start", mono=False, italic=False):
        fam = MONO if mono else SANS
        st = ' font-style="italic"' if italic else ""
        self.extra.append(f'<text x="{x}" y="{y}" fill="{color}" font-size="{size}" font-weight="{weight}" font-family="{fam}" text-anchor="{anchor}"{st}>{s}</text>')

    def legend(self, y, items):
        out = [f'<line x1="24" y1="{y - 8}" x2="{self.w - 24}" y2="{y - 8}" stroke="rgba(15,23,42,0.10)" stroke-width="0.8"/>',
               f'<text x="24" y="{y + 12}" fill="{MUTED}" font-size="8" font-family="{MONO}" letter-spacing="0.14em">LEGEND</text>']
        x = 96
        for kind, label in items:
            fill, stroke, dash = KINDS[kind]
            d = f' stroke-dasharray="{dash}"' if dash else ""
            out.append(f'<rect x="{x}" y="{y + 2}" width="20" height="12" rx="3" fill="{fill}" stroke="{stroke}" stroke-width="1"{d}/>')
            out.append(f'<text x="{x + 28}" y="{y + 12}" fill="{MUTED}" font-size="8" font-family="{MONO}">{label}</text>')
            x += 28 + len(label) * 4.9 + 28
        self.extra.append("".join(out))

    def save(self):
        mk = lambda n, c: (f'<marker id="{self.slug}-{n}" markerWidth="8" markerHeight="6" refX="7" refY="3" orient="auto">'
                           f'<polygon points="0 0, 8 3, 0 6" fill="{c}"/></marker>')
        svg = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {self.w} {self.h}" role="img" '
               f'aria-labelledby="{self.slug}-title {self.slug}-desc" width="{self.w}" height="{self.h}">'
               f'<title id="{self.slug}-title">{self.title}</title><desc id="{self.slug}-desc">{self.desc}</desc>'
               f'<defs>{mk("arrow", MUTED)}{mk("arrow-accent", CYAN)}{mk("arrow-warn", AMBER)}</defs>'
               f'<rect width="100%" height="100%" fill="{PAPER}"/>'
               + "".join(self.zones) + "".join(self.lines) + "".join(self.boxes) + "".join(self.labels) + "".join(self.extra) + "</svg>\n")
        (HERE / f"{self.slug}.svg").write_text(svg)


def elbow_h_v_h(x1, y1, x2, y2, mid):
    """right -> vertical -> right, rounded corners r=8."""
    sgn = 1 if y2 > y1 else -1
    return f"M{x1},{y1} H{mid - 8} Q{mid},{y1} {mid},{y1 + 8 * sgn} V{y2 - 8 * sgn} Q{mid},{y2} {mid + 8},{y2} H{x2}"


# ------------------------------------------------------------------------------------------------ 1. architecture
def architecture():
    s = Svg("architecture", 960, 440, "Owler architecture",
            "Sources feed deterministic S0 mappers and an S1 LLM extractor; candidates pass a filter chain, alignment and the S2 gate into one DuckDB store, read through CLI, MCP, SPARQL and Parquet.")
    s.node(24, 172, 128, 72, "Sources", ["tracker exports", "git history", "documents (ADRs)"], "ext")
    s.node(212, 76, 144, 72, "Rule-based mappers", ["deterministic Python,", "no model"], "step", "S0")
    s.node(212, 172, 144, 72, "LLM extractor", ["LLM, local inference", "JSON schema + modality"], "step", "S1")
    s.node(212, 268, 144, 72, "Evidence scorer", ["classifier (categorizer)", "P(yes) per fact"], "opt")
    s.node(412, 172, 136, 72, "Pre-checks", ["modality, self-loop", "quote grounding"], "step")
    s.node(588, 172, 120, 72, "Entity matching", ["key, alias,", "embedder vectors"], "step")
    s.node(744, 172, 128, 72, "Validation gate", ["types, ranges, SHACL", "on the 1-hop delta"], "focal", "S2")
    s.node(744, 320, 160, 72, "Fact store", ["embedded database", "sources by SHA-256"], "focal")
    s.node(520, 320, 176, 72, "Query tools", ["CLI --json, MCP (RO)", "SPARQL view, Parquet"], "store")
    # arrows
    s.arrow("M152,196 H176 Q184,196 184,188 V120 Q184,112 192,112 H212")  # Sources -> S0 (elbow up)
    s.arrow("M152,220 H212")
    s.arrow(elbow_h_v_h(356, 112, 412, 190, 392))                             # S0 -> filter
    s.arrow("M356,226 H412")                                                  # S1 -> filter
    s.arrow("M284,244 V268")                                                  # S1 -> categorizer
    s.arrow("M548,208 H588")
    s.arrow("M708,208 H744")
    s.arrow("M840,244 V320", "accent")
    s.arrow("M744,356 H696")
    s.arrow("M356,304 H768 Q776,304 776,296 V244", dash=True)               # categorizer -> gate (rank)
    s.label(500, 304, "RANK P(YES)")
    s.vlabel(284, 256, "SCORE", "right")
    s.vlabel(840, 282, "COMMIT", "right")
    s.label(720, 356, "READ")
    s.node(588, 56, 284, 72, "Refused is not lost", ["every rejected candidate becomes a proposal", "with a reason; a person or agent reviews it"], "warn")
    s.legend(412, [("focal", "validation and store"), ("step", "processing step"), ("opt", "scores only, never writes"), ("warn", "note")])
    s.save()


# ------------------------------------------------------------------------------------------------ 2. lifecycle
def lifecycle():
    s = Svg("lifecycle", 960, 400, "Life of one candidate fact",
            "A candidate fact passes six checks in order. Failing any check sends it to the proposals queue with a reason; passing all creates an assertion with evidence.")
    names = [
        ("1 Schema", ["unknown_predicate", "unknown_class", "unkeyed_*", "bad_key:<Class>"]),
        ("2 Modality", ["non_factual:<m>", "m = negated,", "hypothetical,", "counterfactual"]),
        ("3 Self loop", ["self_reference"]),
        ("4 Quote", ["quote_not_in_source", "quote_too_short"]),
        ("5 Validation", ["gate: domain,", "range, enum, SHACL", "conflict: functional"]),
        ("6 Evidence score", ["low_support", "classifier P(yes)", "below 0.5"]),
    ]
    x0, w, gap = 56, 112, 16
    xs = [x0 + i * (w + gap) for i in range(6)]
    for i, (n, subs) in enumerate(names):
        s.node(xs[i], 84, w, 96, n, subs, "step")
    # accepted box
    s.node(824, 84, 112, 96, "Accepted", ["assertion", "+ evidence row", "(quote, anchor)"], "focal")
    s.arrow("M24,132 H56")
    s.text(24, 116, "CANDIDATE", 8, MUTED, 500, "start", True)
    for i in range(5):
        s.arrow(f"M{xs[i] + w},132 H{xs[i + 1]}")
    s.arrow(f"M{xs[5] + w},132 H824", "accent")
    # queue bar
    s.node(56, 284, 880, 48, "Proposals queue", ["quarantine rows: reason, quote, chunk, rank; deduplicated; reviewed with `owler review`"], "warn")
    for i in range(6):
        cx = xs[i] + w / 2
        s.arrow(f"M{cx},180 V284", "warn", dash=True)
    s.vlabel(xs[0] + w / 2, 232, "REFUSED", "right")
    s.legend(364, [("step", "check"), ("focal", "accepted"), ("warn", "refused, kept for review")])
    s.text(824, 72, "ORDER MATTERS: CHEAP CHECKS FIRST", 8, MUTED, 500, "end", True)
    s.save()


# ------------------------------------------------------------------------------------------------ 3. gold anatomy
def gold_anatomy():
    s = Svg("gold-anatomy", 960, 460, "Anatomy of the golden dataset",
            "The data folder feeds the gold files: gold.yaml, s1_evidence.yaml, negatives.yaml and cqs.yaml. check_gold.py and the evaluator read them, and s1_cache.jsonl replays recorded model answers.")
    s.node(24, 168, 168, 120, "data/", ["issues.json 70 records", "git_log.txt 27 commits", "adr/ 20 ADRs"], "ext")
    s.node(272, 40, 208, 80, "gold.yaml", ["s0 324  s1 63  triage 54", "thresholds (floors)"], "focal")
    s.node(272, 148, 208, 80, "s1_evidence.yaml", ["quote + source + explicit flag", "for each of the 63 S1 facts"], "step")
    s.node(272, 256, 208, 80, "negatives.yaml", ["29 look-alikes that must", "NOT become facts"], "warn")
    s.node(272, 364, 208, 56, "cqs.yaml", ["25 competency questions (SPARQL)"], "step")
    s.node(560, 40, 160, 80, "evaluate.py", ["precision, recall, AUC", "triage, CQ, provenance"], "step")
    s.node(560, 200, 160, 96, "check_gold.py", ["static + rules-only + oracle", "runs; live audit"], "step")
    s.node(784, 148, 152, 80, "s1_cache.jsonl", ["recorded model answers", "offline replay"], "store")
    s.node(784, 320, 152, 80, "Engine", ["same code path as", "production ingest"], "step")
    # data -> gold files (fan from data right edge)
    s.arrow("M192,196 H224 Q232,196 232,188 V88 Q232,80 240,80 H272")
    s.arrow("M192,228 H272")
    s.arrow("M192,248 H224 Q232,248 232,256 V288 Q232,296 240,296 H272")
    s.arrow("M192,268 H208 Q216,268 216,276 V384 Q216,392 224,392 H272")
    s.label(232, 228, "QUOTES")
    # gold -> evaluate
    s.arrow("M480,80 H560")
    s.label(520, 80, "READ")
    # gold files -> check_gold
    s.arrow("M480,188 H520 Q528,188 528,196 V232 Q528,240 536,240 H560")
    s.arrow("M480,296 H520 Q528,296 528,288 V264 Q528,256 536,256 H560")
    s.arrow("M480,392 H600 Q608,392 608,384 V296", dash=True)
    # evaluate/engine/cache
    s.arrow("M720,248 H760 Q768,248 768,256 V352 Q768,360 776,360 H784")
    s.arrow("M860,228 V320", dash=True)
    s.vlabel(860, 274, "REPLAY", "right")
    s.legend(432, [("focal", "main gold file"), ("step", "consumer / spec"), ("warn", "must not be accepted"), ("store", "recorded answers")])
    s.save()


# ------------------------------------------------------------------------------------------------ 4. verification layers
def verification():
    s = Svg("verification", 960, 420, "How the golden dataset is verified",
            "Four layers, from static file checks to a live audit. The first three need no model and prove the gold is consistent; only the live run measures a model.")
    xs = [24, 262, 500, 738]
    w = 198
    heads = [("1 Static checks", ["YAML parses, classes and", "predicates exist, quotes", "verbatim in ONE chunk"], "step"),
             ("2 Rules-only run", ["no LLM, no embedder", "model; mappers only"], "step"),
             ("3 Oracle run", ["LLM answers = gold facts", "scorer answers = gold triage"], "focal"),
             ("4 Live audit", ["real LLM, embedder and", "categorizer; --home store"], "step")]
    proves = [("Proves", ["gold matches schema.yaml", "and the sources byte for byte", "s1_evidence == gold s1"]),
              ("Proves", ["S0 recall 324/324", "lists S0 negatives the", "mappers emit (known gaps)"]),
              ("Proves", ["gold passes gate + SHACL", "P = R = 1.0, CQ 25/25", "17 negatives routed away"]),
              ("Measures", ["precision, recall, AUC,", "triage, CQ, quarantines;", "negatives wrongly accepted"])]
    for i in range(4):
        s.node(xs[i], 56, w, 96, heads[i][0], heads[i][1], heads[i][2])
        s.node(xs[i], 232, w, 96, proves[i][0], proves[i][1], "store" if i < 3 else "warn")
        s.arrow(f"M{xs[i] + w / 2},152 V232")
    for i in range(3):
        s.arrow(f"M{xs[i] + w},104 H{xs[i + 1]}")
    s.text(24, 32, "NO MODEL SERVER NEEDED", 8, LINK, 500, "start", True)
    s.text(738, 32, "MODELS REQUIRED", 8, INK, 500, "start", True)
    s.text(24, 360, "The leak test: feeding every negative in as 'factual' dropped precision to 0.787 and failed cq15, cq21-cq24.", 12, INK, 500)
    s.text(24, 380, "The competency questions therefore detect a leaked negative, not only a missing fact.", 12, MUTED, 400)
    s.legend(396, [("step", "check"), ("focal", "oracle: the key proof"), ("store", "what it proves"), ("warn", "what it measures")])
    s.save()


# ------------------------------------------------------------------------------------------------ 5. review loop
def review():
    s = Svg("review", 960, 500, "Proposal review loop",
            "The reviewer lists and inspects pending proposals, then accepts or rejects them. Accepted facts are re-committed through the full gate, merges join entities, schema proposals are only acknowledged. Every decision is recorded.")
    s.node(24, 164, 160, 88, "Proposal queue", ["held facts, merges,", "schema; pending"], "warn")
    s.node(256, 164, 168, 88, "Reviewer", ["CLI: owler review", "MCP: --allow-review"], "step")
    s.node(520, 40, 200, 88, "Accept held fact", ["re-commit through the gate;", "quote + shapes must pass"], "focal")
    s.node(520, 164, 200, 88, "Accept merge", ["join entities, move facts", "and aliases, retract dupes"], "step")
    s.node(520, 288, 200, 88, "Accept schema", ["acknowledge only;", "schema.yaml is NOT edited"], "step")
    s.node(256, 288, 168, 88, "Reject", ["dismiss, with a note;", "bulk needs a reason"], "step")
    s.node(776, 288, 160, 88, "Decision record", ["accept and reject:", "who, when, why,", "result id"], "store")
    s.arrow("M184,208 H256")
    s.label(220, 208, "SHOW")
    s.arrow(elbow_h_v_h(424, 196, 520, 84, 472))
    s.arrow("M424,208 H520")
    s.arrow(elbow_h_v_h(424, 220, 520, 332, 472))
    s.arrow("M340,252 V288")
    s.vlabel(340, 270, "NO", "right")
    s.arrow("M720,332 H776")
    s.label(748, 332, "AUDIT")
    s.node(24, 408, 912, 48, "Hard rules cannot be accepted", ["missing quote, domain/range/enum, unknown class or predicate, conflict, self reference, bad key: fix the data or the schema, then re-ingest."], "warn")
    s.legend(476, [("focal", "re-checked by the gate"), ("step", "action"), ("store", "audit"), ("warn", "queue and limits")])
    s.save()


if __name__ == "__main__":
    for f in (architecture, lifecycle, gold_anatomy, verification, review):
        f()
    print("ok")

