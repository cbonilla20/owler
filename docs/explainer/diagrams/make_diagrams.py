#!/usr/bin/env python3
"""Generates the Owler explainer diagrams (Zarb skin, light). Run: python3 make_diagrams.py  -> writes *.svg here."""
from html import escape
from itertools import pairwise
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
    s = Svg("architecture", 1040, 600, "Owler architecture",
            "Sources (files, rendered PDFs, Office files, email and recordings, tables, databases, objects in S3 or MinIO buckets) are stored by hash; pinned converters turn non-text files into text, which is chunked. S0 rules, table maps and parsers read structured input; the S1 extractor (a coding agent or an LLM) reads prose only. "
            "Parsers read procedures, glossaries and Ossie models; curated (authored) sources win over extraction. "
            "Every candidate passes pre-checks, entity matching, the S2 gate and, for S1 facts, the support check before it reaches the fact store. "
            "Upkeep (consolidate, drift, check-graph, verify) keeps the store true; reads include paths, context packs and audience views. "
            "Refused candidates go to the proposals queue, where a person or agent reviews them. Three model roles serve the pipeline and never write.")
    # proposals and review (top)
    s.node(312, 40, 144, 64, "Review", ["accept, correct, relabel;", "each change re-checked"], "step")
    s.node(484, 40, 532, 64, "Proposals queue", ["refused candidates with their reason, schema gaps from discovery,", "schema and merge proposals"], "warn")
    s.arrow("M484,72 H456")
    # ingest
    s.node(24, 168, 112, 104, "Sources", ["docs, code, PDFs,", "Office, email, audio;", "CSV, SQL dbs;", "S3/MinIO buckets"], "ext")
    s.node(160, 184, 128, 72, "Source store", ["originals by SHA-256;", "converters render text;", "split into chunks"], "store")
    s.node(312, 112, 144, 72, "Rules, maps, parsers", ["rows (map:), authored;", "diagrams, steps,", "glossary, Ossie"], "step", "S0")
    s.node(312, 256, 144, 72, "Extractor", ["prose only; agent or LLM;", "passes per source,", "section path as context"], "step", "S1")
    s.arrow("M136,220 H160")
    s.arrow(elbow_h_v_h(288, 208, 312, 152, 300))
    s.arrow(elbow_h_v_h(288, 232, 312, 296, 300))
    # write path
    s.node(484, 184, 112, 72, "Pre-checks", ["schema, modality,", "self loop, quote"], "step")
    s.node(616, 184, 104, 72, "Entity matching", ["key, alias,", "vector"], "step")
    s.node(740, 184, 104, 72, "Gate", ["types, enums,", "SHACL, 1 hop"], "focal", "S2")
    s.node(864, 184, 152, 72, "Support check", ["S1 facts only, optional:", "P(yes) >= support_min"], "step")
    s.arrow(elbow_h_v_h(456, 152, 484, 208, 470))
    s.arrow(elbow_h_v_h(456, 296, 484, 232, 470))
    s.arrow("M596,220 H616")
    s.arrow("M720,220 H740")
    s.arrow("M844,220 H864")
    # refusals and proposals
    for x in (540, 792, 940):
        s.arrow(f"M{x},184 V104", "warn", dash=True)
    s.arrow("M668,184 V104", dash=True)
    s.vlabel(540, 144, "REFUSED", "right")
    s.vlabel(668, 144, "MERGE?", "right")
    # store and reads
    s.node(864, 352, 152, 72, "Fact store", ["DuckDB, store format 3:", "assertions, evidence"], "focal")
    s.node(864, 472, 152, 72, "Query tools", ["CLI, MCP, SPARQL, path,", "context pack, dashboard;", "audience views"], "step")
    s.node(688, 480, 152, 64, "Upkeep", ["consolidate, drift,", "check-graph, verify"], "step")
    s.arrow(elbow_h_v_h(840, 512, 864, 400, 856))
    s.arrow("M980,256 V352", "accent")
    s.vlabel(980, 304, "COMMIT", "right")
    s.arrow("M940,424 V472")
    s.vlabel(940, 448, "READ", "right")
    # model roles
    s.zone(296, 344, 556, 120, "MODEL ROLES")
    s.node(468, 376, 136, 72, "s1_discoverer", ["--discover only;", "review only"], "opt")
    s.arrow("M536,376 V356 Q536,348 528,348 H448 Q440,348 440,340 V328", dash=True)
    s.node(312, 376, 144, 72, "s1_extractor", ["Haiku via claude -p,", "or any chat endpoint"], "opt")
    s.node(616, 376, 104, 72, "embedder", ["endpoint,", "or hash"], "opt")
    s.node(740, 376, 104, 72, "categorizer", ["optional;", "Decision-2.0 4-bit"], "opt")
    s.arrow("M424,376 V328", dash=True)
    s.arrow("M668,376 V256", dash=True)
    s.arrow("M820,376 V300 Q820,292 828,292 H872 Q880,292 880,284 V256", dash=True)
    s.text(24, 488, "Roles are bound in models.yaml (databases and buckets: connections.yaml); they propose or score, never write.", 9, MUTED, 400, "start", False, True)
    s.text(24, 501, "The categorizer is optional and also triages S0 records. The transcriber role (Whisper) turns recordings into text.", 9, MUTED, 400, "start", False, True)
    s.text(24, 514, "Schema = Owler core + packs (operations, glossary, locations, semantic_layer, changelog, email) + the domain's own.", 9, MUTED, 400, "start", False, True)
    s.legend(568, [("ext", "input"), ("store", "raw sources"), ("step", "processing step"), ("focal", "gate and validated store"),
                   ("opt", "model role"), ("warn", "refused, kept for review")])
    s.save()


# ------------------------------------------------------------------------------------------------ 2. lifecycle
def lifecycle():
    s = Svg("lifecycle", 1040, 500, "Life of one candidate fact",
            "S0 rules or the S1 model read a chunk and propose a candidate fact. The candidate passes four checks, "
            "entity matching, the gate and the support check, in that order. A failed check sends it to the proposals "
            "queue with a reason. A candidate that passes everything becomes an assertion, or adds evidence to a known one.")
    # --- where a candidate comes from
    s.node(28, 24, 156, 84, "Source chunk", ["one slice of an ADR,", "issue or commit"], "ext")
    s.node(216, 24, 176, 84, "S0 rules or S1 model", ["read the chunk and", "propose facts"], "step")
    s.arrow("M184,66 H216")
    s.arrow("M392,66 H424")
    s.node(424, 24, 588, 84, "", [], "opt")
    s.text(440, 42, "CANDIDATE = ONE PROPOSED FACT, NOT YET TRUE", 8, MUTED, 500, "start", True)
    s.text(440, 66, "ADR-7 —supersedes→ ADR-3", 15, INK, 700, "start", True)
    s.text(440, 88, 'quote "This decision supersedes ADR-3."   modality factual   origin S1   chunk adr-0007', 9, MUTED, 400, "start", True)
    s.text(1004, 66, "example from software-gold50", 9, MUTED, 400, "end", False, True)
    s.arrow("M460,108 V132 Q460,140 452,140 H90 Q82,140 82,148 V176")

    # --- the checks, in code order (engine.commit + pipeline.Pipeline)
    Y, H, W, GAP, X0 = 176, 136, 108, 16, 28
    steps = [
        ("1 Schema", ["Known relation", "and types?"], ["unknown_predicate", "unknown_class", "bad_key", "unkeyed_*"], None),
        ("2 Modality", ["Stated as a fact?"], ["non_factual:", "negated,", "hypothetical,", "counterfactual"], None),
        ("3 Self loop", ["Subject and", "object differ?"], ["self_reference"], None),
        ("4 Quote", ["Is the quote in", "the chunk?"], ["quote_not_in_source", "quote_too_short"], None),
        ("Match", ["Reuse known", "entities"], [], "key, alias, vector"),
        ("5 Gate", ["Types fit? Only", "one value allowed?"], ["gate: types,", "enum, SHACL", "conflict: 2nd value"], None),
        ("6 Support", ["Does the quote", "state this fact?"], ["low_support", "P(yes) < support_min"], "S1, IF SET"),
    ]
    xs = [X0 + i * (W + GAP) for i in range(len(steps))]
    for x, (name, qs, codes, note) in zip(xs, steps):
        is_match = name == "Match"
        kind = "store" if is_match else "step"
        s.node(x, Y, W, H, "", [], kind)
        cx = x + W / 2
        s.text(cx, Y + 22, escape(name if not is_match else "Match entities"), 12, INK, 700, "middle")
        for i, q in enumerate(qs):
            s.text(cx, Y + 42 + i * 13, escape(q), 10, INK, 400, "middle")
        if is_match:
            s.text(cx, Y + 88, "not a check:", 8, MUTED, 400, "middle", True)
            s.text(cx, Y + 99, "never refuses", 8, MUTED, 400, "middle", True)
            s.text(cx, Y + 118, escape(note), 8, MUTED, 400, "middle", True)
            continue
        s.extra.append(f'<line x1="{x + 10}" y1="{Y + 68}" x2="{x + W - 10}" y2="{Y + 68}" stroke="rgba(15,23,42,0.10)" stroke-width="0.8"/>')
        s.text(cx, Y + 81, "IF NO, REASON:", 7, AMBER, 600, "middle", True)
        for i, c in enumerate(codes):
            s.text(x + 10, Y + 94 + i * 11, escape(c), 8, MUTED, 400, "start", True)
        if note:
            s.text(cx, Y - 6, note, 7, AMBER, 600, "middle", True)
    for i in range(len(steps) - 1):
        s.arrow(f"M{xs[i] + W},{Y + 30} H{xs[i + 1]}")
    s.text(xs[1], Y - 6, "PASS → NEXT STEP", 7, MUTED, 600, "start", True)

    # --- outcomes
    OX = xs[-1] + W + GAP
    OW = 1012 - OX
    s.node(OX, Y, OW, 64, "Accepted", ["new assertion", "+ evidence row"], "focal")
    s.node(OX, Y + 72, OW, 64, "Duplicate", ["fact already known:", "+ one evidence row"], "focal")
    s.arrow(f"M{xs[-1] + W},{Y + 30} H{OX}", "accent")
    s.arrow(f"M{xs[-1] + W},{Y + 30} H{OX - 8} Q{OX - 4},{Y + 30} {OX - 4},{Y + 38} V{Y + 96} Q{OX - 4},{Y + 104} {OX},{Y + 104}", "accent")

    # --- refusals
    QY = 368
    qw = xs[-1] + W - X0
    s.node(X0, QY, qw, 56, "Proposals queue", [
        "the refused candidate is kept with its reason, quote and chunk; a person or agent reviews it with `owler review`",
        "discovery (--discover): no fitting predicate or class -> schema_gap; review can accept, correct or reject"], "warn")
    for i, x in enumerate(xs):
        if steps[i][0] == "Match":
            continue
        s.arrow(f"M{x + W / 2},{Y + H} V{QY}", "warn", dash=True)
    s.vlabel(xs[0] + W / 2, (Y + H + QY) / 2, "FAIL", "right")
    s.text(OX + OW / 2, QY + 24, "cheap checks first,", 9, MUTED, 400, "middle", False, True)
    s.text(OX + OW / 2, QY + 37, "model score judged last", 9, MUTED, 400, "middle", False, True)

    s.legend(460, [("ext", "input"), ("opt", "candidate"), ("step", "check"), ("store", "step that never refuses"),
                   ("focal", "stored"), ("warn", "refused, kept for review")])
    s.save()


# ------------------------------------------------------------------------------------------------ 3. gold anatomy
def gold_anatomy():
    s = Svg("gold-anatomy", 960, 460, "Anatomy of the golden dataset",
            "The data folder feeds the gold files: gold.yaml, s1_evidence.yaml, negatives.yaml and cqs.yaml. check_gold.py and the evaluator read them, and s1_cache.jsonl replays recorded model answers.")
    s.node(24, 168, 168, 120, "data/", ["issues.json 70 records", "git_log.txt 27 commits", "adr/ 20 ADRs", "team.sql 3 tables"], "ext")
    s.node(272, 40, 208, 80, "gold.yaml", ["s0 367  s1 71  triage 54", "thresholds (floors)"], "focal")
    s.node(272, 148, 208, 80, "s1_evidence.yaml", ["quote + source + explicit flag", "for each of the 71 S1 facts"], "step")
    s.node(272, 256, 208, 80, "negatives.yaml", ["29 look-alikes that must", "NOT become facts"], "warn")
    s.node(272, 364, 208, 56, "cqs.yaml", ["30 competency questions (SPARQL)"], "step")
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
              ("Proves", ["S0 recall 1.0 on files", "lists S0 negatives the", "mappers emit (known gaps)"]),
              ("Proves", ["gold passes gate + SHACL", "P = R = 1.0, CQ 30/30", "17 negatives routed away"]),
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
            "The reviewer lists and inspects pending proposals, then accepts, corrects or rejects them, and can rename entities. Accepted and corrected facts are re-committed through the full gate, merges join entities, schema proposals are only acknowledged. Every decision is recorded.")
    s.node(24, 164, 160, 88, "Proposal queue", ["held facts, schema gaps,", "merges, schema; pending"], "warn")
    s.node(256, 40, 168, 88, "Correct held fact", ["new class, predicate,", "name or quote; origin", "review; full commit"], "focal")
    s.node(24, 40, 160, 88, "Relabel entity", ["readable name;", "old name kept", "as an alias"], "step")
    s.arrow("M340,164 V128")
    s.arrow("M256,180 H220 Q212,180 212,172 V92 Q212,84 204,84 H184")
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
    s.node(24, 408, 912, 48, "Hard rules cannot be accepted", ["missing quote, domain/range/enum, unknown class or predicate, conflict, self reference, bad key: correct the candidate (every check runs again), or fix the data or schema and re-ingest."], "warn")
    s.legend(476, [("focal", "re-checked by the gate"), ("step", "action"), ("store", "audit"), ("warn", "queue and limits")])
    s.save()


# ------------------------------------------------------------------------------------------------ 6. onboarding
def onboarding():
    s = Svg("onboarding", 1040, 420, "Onboarding a new domain",
            "New material is first ingested with --discover by a stronger model; the report groups what the schema cannot hold. "
            "A person writes the schema from Owler's core plus a domain pack, listing per source what the extractor may propose and "
            "turning on parsers for diagrams and trees. Strict ingest follows; review accepts, corrects or rejects, and a new gap "
            "loops back to the schema.")
    steps = [("New material", ["docs, specs, ADRs,", "trackers, git"], "ext", None),
             ("Discover", ["ingest --discover", "s1_discoverer", "scratch store"], "opt", "1"),
             ("Report", ["possible schema", "additions, hints,", "refusals by reason"], "step", "2"),
             ("Schema", ["extends: [core]", "+ domain pack;", "s1 list per source"], "focal", "3"),
             ("Ingest", ["s1_extractor + gate;", "blocks: parsers for", "diagrams and trees"], "step", "4"),
             ("Review", ["accept, correct,", "relabel, reject"], "step", "5")]
    xs = [24 + i * 168 for i in range(6)]
    for x, (name, subs, kind, tag) in zip(xs, steps):
        s.node(x, 132, 148, 96, name, subs, kind, tag)
    for a, b in pairwise(xs):
        s.arrow(f"M{a + 148},180 H{b}")
    s.arrow(f"M{xs[5] + 74},132 V100 Q{xs[5] + 74},92 {xs[5] + 66},92 H{xs[3] + 82} Q{xs[3] + 74},92 {xs[3] + 74},100 V132")
    s.label((xs[5] + xs[3]) / 2 + 74, 92, "NEW GAP: CHANGE THE SCHEMA")
    s.node(xs[1], 264, 148, 64, "Never stored", ["gaps go to review", "as schema_gap"], "warn")
    s.node(xs[3], 264, 148, 64, "Core", ["Component, Concept,", "partOf, dependsOn, informs"], "store")
    s.node(xs[4], 264, 148, 64, "Small prompt", ["each source lists", "its few predicates"], "store")
    for x in (xs[1], xs[3], xs[4]):
        s.arrow(f"M{x + 74},228 V264", dash=True)
    s.text(24, 64, "A STRONGER MODEL FINDS THE CATEGORIES ONCE; THE GATE AND THE SCHEMA KEEP EVERY LATER RUN STRICT", 8, MUTED, 500, "start", True)
    s.legend(372, [("ext", "input"), ("opt", "model role, review only"), ("step", "step"), ("focal", "the contract"),
                   ("store", "rule"), ("warn", "guard")])
    s.save()


# ------------------------------------------------------------------------------------------------ 7. agent harness
def agent_harness():
    s = Svg("agent-harness", 1040, 420, "A coding agent as the extractor",
            "owler ingest collects only the S1 prompts the store has no answer for, writes them in batches and asks a "
            "headless coding agent (claude -p on Haiku, no tools) for each batch in parallel. Every answer is validated "
            "against its output schema before it enters the cache; the ingest then replays the cache through the "
            "unchanged pipeline. Failed batches are retried, then the ingest stops with the answered ones kept.")
    s.text(24, 32, "THE AGENT ONLY ANSWERS PROMPTS; THE SAME CHECKS, GATE AND EVIDENCE RULES DECIDE (DECISIONS 74, 78)", 8, MUTED, 500, "start", True)
    y, h = 64, 76
    s.node(24, y, 120, h, "owler ingest", ["files, --discover", "or smoke --record"], "ext")
    s.node(172, y, 136, h, "Missing prompts", ["only prompts with", "no cached answer"], "store")
    s.node(336, y, 128, h, "Batches", ["batch-NNN.json,", "15 prompts each"], "step")
    s.node(492, y, 160, h, "Headless harness", ["claude -p, no tools,", "--json-schema reply"], "focal", "8 IN PARALLEL")
    s.node(680, y, 136, h, "Validate", ["every key against", "its output schema"], "step")
    s.node(844, y, 172, h, "S1 cache", ["keyed by model, prompt,", "schema and input"], "store")
    for a, b in ((144, 172), (308, 336), (464, 492), (652, 680), (816, 844)):
        s.arrow(f"M{a},{y + h // 2} H{b}", "accent" if a == 816 else "default")
    # below: replay into the unchanged pipeline
    s.node(844, 216, 172, 72, "Replay", ["filters, gate, support:", "the same as any model"], "step")
    s.node(844, 328, 172, 64, "Fact store", ["facts with verbatim quotes"], "focal")
    s.arrow(f"M930,{y + h} V216", "accent")
    s.arrow("M930,288 V328", "accent")
    # failures and logs
    s.node(624, 216, 192, 72, "Retry, then stop", ["exit 2; answered batches stay", "cached, a rerun asks the rest"], "warn")
    s.arrow(f"M748,{y + h} V216", "warn", dash=True)
    s.vlabel(748, 178, "INVALID", "right")
    s.node(416, 216, 176, 72, "run-log.jsonl", ["tokens, cost, seconds,", "errors per call"], "store")
    s.arrow(f"M572,{y + h} V216", dash=True)
    # manual path and adapters
    s.node(24, 216, 340, 72, "Without a harness: the manual path", ["owler agent prompts -> subagents answer the batches", "-> owler agent answers (same validation)"], "opt")
    s.node(24, 328, 340, 64, "Other harnesses", ["kind command (any CLI from a template) or a package", "registered under the entry point owler.harnesses"], "opt")
    s.text(416, 340, "Golden set, fresh store: 72 prompts, 5 batches,", 10, INK, 600)
    s.text(416, 356, "30 s, $0.03, 0 quotes not in the text;", 10, INK, 600)
    s.text(416, 372, "S1 precision 1.00, recall 0.937 (one run).", 10, INK, 600)
    s.text(416, 388, "Your documents go to the agent's provider.", 9, MUTED, 400, "start", False, True)
    s.save()


# ------------------------------------------------------------------------------------------------ 8. tables and databases
def tables():
    s = Svg("tables", 1040, 460, "Tables and databases as sources",
            "The domain says what to read: a format: sql source with a query and a map. The user says where: a "
            "connections profile with read-only connections whose credentials come from environment variables. "
            "owler ingest-db runs the query, stores the rows as a canonical JSONL snapshot and chunks it one row per "
            "chunk. The map turns each row into facts whose quote is the column and value pair, so they re-verify. "
            "The facts take the same write path and join the entities found in prose.")
    s.text(24, 32, "ROWS TO FACTS WITHOUT PYTHON; EVIDENCE POINTS AT THE ROWS THAT WERE READ (DECISIONS 80, 81)", 8, MUTED, 500, "start", True)
    s.node(24, 60, 168, 76, "Database", ["SQLite, DuckDB files;", "Postgres, MySQL via DuckDB"], "ext")
    s.node(24, 168, 168, 76, "connections.yaml", ["WHERE: per user,", "DSN from env vars only"], "opt")
    s.node(24, 276, 168, 92, "schema.yaml source", ["WHAT: format: sql,", "query, map: (class, key,", "facts, valid_from)"], "opt")
    s.node(232, 160, 136, 92, "ingest-db", ["runs the query", "read-only; one", "source per kind"], "focal")
    s.arrow("M192,98 H212 Q220,98 220,106 V192 Q220,200 228,200 H232")
    s.arrow("M192,206 H232")
    s.arrow("M192,322 H212 Q220,322 220,314 V220 Q220,212 228,212 H232")
    s.node(400, 160, 148, 92, "Row snapshot", ["canonical JSONL, sorted;", "stored by SHA-256:", "same rows = unchanged"], "store")
    s.node(580, 160, 140, 92, "Row chunk", ['{"component": "Gate",', '"since": "2024-03-01",', '"team_id": "platform"}'], "step")
    s.node(752, 160, 128, 92, "map:", ["row -> facts; quote =", '"team_id": "platform"'], "step")
    s.node(912, 160, 104, 92, "Write path", ["checks, gate,", "evidence"], "step")
    for a, b in ((368, 400), (548, 580), (720, 752), (880, 912)):
        s.arrow(f"M{a},206 H{b}")
    s.node(912, 300, 104, 64, "Fact store", ["one graph"], "focal")
    s.arrow("M964,252 V300", "accent")
    # the join, as an example
    s.zone(400, 296, 488, 132, "ONE GRAPH: TABLE ROWS JOIN THE PROSE")
    s.text(420, 336, "ADR-10 —affects→ Storage layer", 13, INK, 700, "start", True)
    s.text(420, 352, "S1, from the ADR prose", 9, MUTED, 400, "start", True)
    s.text(420, 380, "Storage layer —ownedBy→ team/data —ledBy→ @erin", 13, INK, 700, "start", True)
    s.text(420, 396, "S0, from the ownership and teams tables", 9, MUTED, 400, "start", True)
    s.text(420, 418, "cq27 “Which team owns what ADR-10 changes?” -> team/data", 10, LINK, 600, "start", True)
    s.save()


# ------------------------------------------------------------------------------------------------ 9. rendered sources
def renditions():
    s = Svg("renditions", 1040, 430, "Rendered sources: PDFs, Office files, email, images and recordings",
            "A local file or an object in an S3 or MinIO bucket is given a source kind by the schema's route globs, "
            "else by its file type; a file no kind claims is listed as skipped. A pinned converter turns it into a "
            "UTF-8 rendition: parsers first, OCR or Whisper only where there is no text. The rendition is chunked "
            "with a location (page, sheet and row, slide, time range) and goes through the unchanged pipeline. The "
            "original bytes are kept by hash and the converter is recorded, so evidence re-verifies and drift "
            "re-renders only a file whose bytes changed.")
    s.text(24, 32, "A NON-TEXT FILE BECOMES TEXT ONCE, BY A CONVERTER ON RECORD; EVERY LATER RULE IS UNCHANGED (DECISIONS 111, 112)", 8, MUTED, 500, "start", True)
    y, h = 64, 80
    s.node(24, y, 140, h, "File or object", ["a local path, or", "s3://bucket/key"], "ext")
    s.node(192, y, 140, h, "Route", ["route: globs, then", "the first bytes,", "then the extension"], "step")
    s.node(360, y, 156, h, "Converter", ["parsers first; OCR or", "Whisper only where", "there is no text"], "focal", "PINNED")
    s.node(544, y, 172, h, "Rendition", ["UTF-8 text; each chunk", "carries its location"], "store")
    s.node(744, y, 140, h, "Same pipeline", ["S0 maps, S1, checks,", "gate, evidence"], "step")
    s.node(912, y, 104, h, "Fact store", ["quotes from", "the rendition"], "focal")
    for a, b in ((164, 192), (332, 360), (516, 544), (716, 744), (884, 912)):
        s.arrow(f"M{a},{y + h // 2} H{b}", "accent" if a == 884 else "default")
    y2 = 192
    s.node(24, y2, 140, 80, "Original bytes", ["content-addressed;", "drift compares these", "before re-rendering"], "store")
    s.node(192, y2, 140, 80, "Skipped", ["no kind matches, or", "two kinds share it:", "listed, never guessed"], "warn")
    s.node(360, y2, 156, 80, "On record", ["original_sha256,", "converter name,", "version, options"], "opt")
    s.arrow(f"M94,{y + h} V{y2}", dash=True)
    s.arrow(f"M262,{y + h} V{y2}", "warn", dash=True)
    s.arrow(f"M438,{y + h} V{y2}", dash=True)
    s.zone(544, y2, 472, 112, "EVIDENCE LOCATION BY FORMAT")
    rows = (("pdf, image", "page 3"), ("xlsx", "Owners!row 12, column team"), ("pptx", "slide 4"),
            ("subtitles, audio", "00:01:02.000-00:01:09.500"), ("docx, html, email", "the section, as markdown headings"))
    for i, (fmt, loc) in enumerate(rows):
        s.text(564, y2 + 36 + i * 16, fmt, 10, MUTED, 500, "start", True)
        s.text(720, y2 + 36 + i * 16, escape(loc), 10, INK, 600, "start", True)
    s.zone(24, 328, 992, 84, "CONVERTERS")
    s.text(44, 356, "Tier 0, parsed, no model:", 10, INK, 700)
    s.text(200, 356, "docx, pptx, html, email, subtitles (standard library); pdf text layer and xlsx (owler[docs]).", 10, INK, 400)
    s.text(44, 374, "Tier 1, fixed model:", 10, INK, 700)
    s.text(200, 374, "Tesseract OCR for pages without text and for images; ffmpeg + the transcriber role (Whisper, temperature 0).", 10, INK, 400)
    s.text(44, 396, "Charts in Word and PowerPoint become tables of their data. No vision model looks at a picture.", 9, MUTED, 400, "start", False, True)
    s.save()


if __name__ == "__main__":
    for f in (architecture, lifecycle, gold_anatomy, verification, review, onboarding, agent_harness, tables, renditions):
        f()
    print("ok")

