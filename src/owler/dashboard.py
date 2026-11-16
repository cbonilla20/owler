"""Visual dashboard over one store (roadmap step 13, decision 62). Read-only: one self-contained HTML file.

`build()` gathers everything a reviewer needs to check a built ontology in one pass over the store:
- the schema (classes, predicates, source kinds) with how much of it the data uses;
- the entity graph: every live fact with all its evidence, each quote re-verified against its source blob;
- refused candidates by reason, discovery suggestions, merge and other proposals;
- the full-graph SHACL check (run, not saved), contradictions, competency questions, drift against the sources'
  current state (decision 88; it reads the files and databases, so `--if-needed` does not see their changes);
- insights: plain-language findings computed from the above (gaps, hubs, islands, thin evidence, ...).

`to_html()` embeds that data in `dashboard.html` (vanilla JS, no network). Nothing writes to the store or next to it;
the caller chooses where the HTML file goes.
"""

from __future__ import annotations

import json
import re
from collections import Counter, defaultdict
from datetime import UTC, datetime
from importlib import resources
from pathlib import Path

from . import query, thresholds
from . import report as rep
from .evidence import Verifier
from .store import Store

LIVE = "a.status='accepted' AND a.retracted_at IS NULL"
_IDENT = re.compile(r"^[a-z][a-z0-9]*(?:_[a-z0-9]+)+$")
NEAR_THRESHOLD = 0.1          # accepted S1 facts this close above support_min are listed for review first


def _short(uri: str) -> str:
    return uri.split("/")[-1].removeprefix("file:")


def _components(nodes: list[str], edges: list[tuple[str, str]]) -> list[list[str]]:
    parent = {n: n for n in nodes}

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for a, b in edges:
        if a in parent and b in parent:
            parent[find(a)] = find(b)
    groups = defaultdict(list)
    for n in nodes:
        groups[find(n)].append(n)
    return sorted(groups.values(), key=len, reverse=True)


def build(eng: Store, checks: bool = True, limit: int = 2000) -> dict:
    """Everything the dashboard shows. `checks=False` skips SHACL, contradictions and CQs (faster)."""
    c, ns, sc = eng.conn, eng.cfg.namespace, eng.schema

    # ---- sources and chunks
    sources = {r["id"]: {"id": r["id"], "uri": r["uri"], "name": _short(r["uri"]), "kind": r["kind"],
                         "sha256": r["sha256"], "size": r["size"], "ingested_at": str(r["ingested_at"])[:19],
                         "chunks": 0, "facts": 0, "s1_facts": 0, "refused": 0}
               for r in c.execute("SELECT * FROM source WHERE namespace=? ORDER BY uri", (ns,))}
    chunk_src, chunk_sec = {}, {}
    for r in c.execute("SELECT id, source_id, locator FROM chunk"):
        chunk_src[r["id"]] = r["source_id"]
        try:
            chunk_sec[r["id"]] = json.loads(r["locator"]).get("slug")
        except (ValueError, AttributeError):
            chunk_sec[r["id"]] = None
        if r["source_id"] in sources:
            sources[r["source_id"]]["chunks"] += 1

    # ---- entities
    ents = {r["id"]: {"id": r["id"], "cls": r["class"], "key": r["canonical_key"], "label": r["label"],
                      "aliases": [], "deg": 0, "facts": 0}
            for r in c.execute("SELECT id, class, canonical_key, label FROM entity WHERE namespace=?", (ns,))}
    for r in c.execute("SELECT entity_id, raw FROM alias"):
        e = ents.get(r["entity_id"])
        if e is not None and r["raw"] not in e["aliases"] and r["raw"] not in (e["key"], e["label"]):
            e["aliases"].append(r["raw"])

    # ---- live facts with every evidence row, re-verified
    ver = Verifier(eng.cfg)
    evs = defaultdict(list)
    for v in c.execute("SELECT v.assertion_id, v.source_id, v.chunk_id, v.quote, v.anchor_type, v.anchor, "
                       "s.sha256 sha, c.locator, c.text ctext FROM evidence v JOIN source s ON s.id=v.source_id "
                       "JOIN chunk c ON c.id=v.chunk_id"):
        evs[v["assertion_id"]].append({"src": v["source_id"], "q": v["quote"], "sec": chunk_sec.get(v["chunk_id"]),
                                       "ok": ver.check(v["sha"], v["locator"], v["ctext"], v["anchor_type"],
                                                                 v["anchor"], v["quote"])})
    facts = []
    for a in c.execute(f"SELECT a.* FROM assertion a WHERE a.namespace=? AND {LIVE} ORDER BY a.predicate, a.id", (ns,)):
        ev = evs.get(a["id"], [])
        facts.append({"id": a["id"], "s": a["subject"], "p": a["predicate"], "o": a["object"],
                      "ent": bool(a["object_is_entity"]), "origin": a["origin"], "kind": a["kind"],
                      "rank": round(a["s1_rank"], 3) if a["s1_rank"] is not None else None,
                      "at": str(a["recorded_at"])[:19], "ev": ev})
        for e in ev:
            if e["src"] in sources:
                sources[e["src"]]["facts"] += 1
                sources[e["src"]]["s1_facts"] += a["origin"] == "s1"
        for side in (a["subject"], a["object"] if a["object_is_entity"] else None):
            if side in ents:
                ents[side]["facts"] += 1
        if a["object_is_entity"] and a["subject"] in ents and a["object"] in ents:
            ents[a["subject"]]["deg"] += 1
            ents[a["object"]]["deg"] += 1

    # ---- schema with usage
    live_by_pred = Counter(f["p"] for f in facts)
    origin_by_pred = defaultdict(Counter)
    for f in facts:
        origin_by_pred[f["p"]][f["origin"]] += 1
    ents_by_cls = Counter(e["cls"] for e in ents.values())
    pairs = Counter((f["p"], ents[f["s"]]["cls"], ents[f["o"]]["cls"]) for f in facts
                    if f["ent"] and f["s"] in ents and f["o"] in ents)

    # ---- refused, suggestions, hints: the ingestion report over the whole store, every refusal kept
    r = rep.build(eng, examples=limit)
    refused_by_pred = Counter()
    for g in r["refused_by_reason"]:
        for p, n in g["by_predicate"].items():
            refused_by_pred[p] += n
    for p in c.execute("SELECT payload FROM proposal WHERE namespace=? AND kind='quarantine'", (ns,)):
        sid = chunk_src.get(json.loads(p["payload"]).get("chunk_id"))
        if sid in sources:
            sources[sid]["refused"] += 1

    classes = [{"name": n, "parent": d.parent, "description": d.description, "key_pattern": d.key_pattern,
                "required": d.required, "entities": ents_by_cls.get(n, 0), "triage": bool(d.triage)}
               for n, d in sc.classes.items()]
    for n in sorted(set(ents_by_cls) - set(sc.classes)):          # classes in the store but not in the schema
        classes.append({"name": n, "parent": None, "description": "(not in schema.yaml)", "key_pattern": None,
                        "required": [], "entities": ents_by_cls[n], "triage": False})
    predicates = [{"name": n, "domain": d.domains(), "range": d.ranges(), "functional": d.functional, "s1": d.s1,
                   "description": d.description, "same_as": d.same_as, "enum": d.enum,
                   "inverse": d.inverse, "reason": d.reason,
                   "cardinality": d.cardinality.model_dump() if d.cardinality else None,
                   "live": live_by_pred.get(n, 0), "by_origin": dict(origin_by_pred.get(n, {})),
                   "refused": refused_by_pred.get(n, 0)} for n, d in sc.predicates.items()]
    src_kinds = [{"name": n, "format": d.format, "mapper": d.mapper, "s1": d.s1, "blocks": bool(d.blocks),
                  "changelog": d.changelog, "ingested": sum(1 for s in sources.values() if s["kind"] == n)}
                 for n, d in sc.sources.items()]

    # ---- proposals other than quarantine
    def ent_ref(eid):
        e = ents.get(eid)
        return {"id": eid, "cls": e["cls"], "name": e["key"] or e["label"]} if e else {"id": eid, "cls": "?", "name": eid}

    merges, other = [], Counter()
    for p in c.execute("SELECT id, kind, status, payload FROM proposal WHERE namespace=? AND kind<>'quarantine' "
                       "ORDER BY id", (ns,)):
        d = json.loads(p["payload"])
        if p["kind"] == "merge":
            merges.append({"id": p["id"], "status": p["status"], "label": d.get("label"),
                           "similarity": d.get("similarity"), "near": ent_ref(d.get("near")),
                           "new": ent_ref(d.get("new"))})
        else:
            other[f"{p['kind']} ({p['status']})"] += 1

    # ---- S1 confidence: accepted vs refused by the support check
    ranks_acc = [f["rank"] for f in facts if f["origin"] == "s1" and f["rank"] is not None]
    ranks_low = [json.loads(p["payload"]).get("s1_rank") for p in c.execute(
        "SELECT payload FROM proposal WHERE namespace=? AND kind='quarantine' AND payload LIKE '%\"low_support\"%'",
        (ns,))]
    ranks_low = [round(x, 3) for x in ranks_low if x is not None]

    # ---- checks
    prov = {"evidence_rows": sum(len(v) for v in evs.values()),
            "verified": sum(e["ok"] for v in evs.values() for e in v),
            "facts": len(facts), "without_evidence": sum(1 for f in facts if not f["ev"])}
    ok_facts = sum(1 for f in facts if f["ev"] and all(e["ok"] for e in f["ev"]))
    prov["completeness"] = round(ok_facts / len(facts), 4) if facts else 1.0
    gc = con = cqs = dr = None
    errors = {}
    if checks:
        try:
            from . import drift
            dr = drift.check(eng, limit=50)
        except Exception as e:  # noqa: BLE001 - a broken check must not hide the rest of the page (decision 62)
            errors["drift"] = f"{type(e).__name__}: {e}"
        try:
            gc = query.graph_check(eng, limit=limit, save=False)
        except Exception as e:  # noqa: BLE001 - a broken check must not hide the rest of the page (decision 62)
            errors["graph_check"] = f"{type(e).__name__}: {e}"
        try:
            from . import contradictions
            con = contradictions.find(eng, limit=limit)
        except Exception as e:  # noqa: BLE001 - a broken check must not hide the rest of the page (decision 62)
            errors["contradictions"] = f"{type(e).__name__}: {e}"
        try:
            cqs = query.run_cqs(eng)
            if cqs.get("error"):
                cqs = None
        except Exception as e:  # noqa: BLE001 - a broken check must not hide the rest of the page (decision 62)
            errors["cqs"] = f"{type(e).__name__}: {e}"

    data = {
        "meta": {"home": str(eng.cfg.home), "domain": str(eng.cfg.domain), "namespace": ns,
                 "schema_version": sc.version, "generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
                 "extractor": eng.cfg.llm_model, "support_min": eng.cfg.support_min, "checks": checks,
                 "thresholds": thresholds.table(eng.cfg, eng.schema)},
        "classes": classes, "predicates": predicates,
        "pairs": [{"p": p, "d": dc, "r": rc, "n": n} for (p, dc, rc), n in sorted(pairs.items())], "source_kinds": src_kinds,
        "sources": sorted(sources.values(), key=lambda s: s["uri"]),
        "entities": list(ents.values()), "facts": facts,
        "refused": r["refused_by_reason"], "refused_total": r["totals"]["refused"],
        "refused_review_status": r["totals"].get("refused_review_status") or {},
        "by_source_kind": r["by_source_kind"], "suggestions": r["schema_suggestions"], "hints": r["hints"],
        "merges": merges, "other_proposals": dict(other),
        "ranks": {"accepted": ranks_acc, "low_support": ranks_low},
        "provenance": prov, "graph_check": gc, "graph_check_saved": query.graph_check_state(eng),
        "contradictions": con, "cqs": cqs, "drift": dr, "errors": errors,
    }
    data["insights"] = insights(data)
    return data


def insights(d: dict) -> list[dict]:
    """Findings ranked bad > warn > info > good. Each says what triggered it and points at entities or a tab."""
    out = []
    add = lambda level, title, detail, refs=None, tab=None: out.append(
        {"level": level, "title": title, "detail": detail, "refs": (refs or [])[:40], "tab": tab})
    ents = {e["id"]: e for e in d["entities"]}
    facts = d["facts"]
    name = lambda eid: (ents[eid]["key"] or ents[eid]["label"]) if eid in ents else eid

    p = d["provenance"]
    if p["facts"]:
        if p["completeness"] == 1.0:
            add("good", "Every fact has a verified quote",
                f"{p['verified']} evidence rows re-read from the source blobs; all match their anchors.", tab="facts")
        else:
            bad = [f["s"] for f in facts if not f["ev"] or not all(e["ok"] for e in f["ev"])]
            add("bad", f"{len(bad)} facts have a quote that no longer verifies",
                f"Provenance completeness {p['completeness']:.1%}. The source blob, chunk or anchor changed; "
                "run `owler verify` and re-ingest the source.", bad, "facts")

    gc = d.get("graph_check")
    if gc is not None:
        if gc["conforms"]:
            add("good", "Full-graph SHACL check passes", "Gate shapes and required predicates hold on the whole graph.",
                tab="checks")
        else:
            bk = ", ".join(f"{k} {v}" for k, v in gc["by_kind"].items())
            add("bad" if gc["by_kind"].get("conflict") else "warn", f"{gc['violations']} SHACL violations ({bk})",
                "`missing_required`: an entity lacks a predicate its class requires (often an entity named only in "
                "prose). `conflict`: a one-value predicate has two values.",
                [v["entity"].get("id") for v in gc["results"] if v["entity"].get("id")], "checks")
    con = d.get("contradictions")
    if con and con["contradictions"]:
        bk = ", ".join(f"{k} {v}" for k, v in con["by_kind"].items())
        add("warn", f"{con['contradictions']} possible contradictions ({bk})",
            "Facts another passage denies, facts only a replaced document states, or one-value conflicts. "
            "Each has the quotes on both sides.", tab="checks")
    cqs = d.get("cqs")
    if cqs and cqs["total"]:
        failed = [r["id"] for r in cqs["results"] if not r["passed"]]
        add("good" if not failed else "warn", f"Competency questions: {cqs['passed']}/{cqs['total']} pass",
            ("Failing: " + ", ".join(failed) + ". Each shows what the query returned and what was expected.")
            if failed else "Every question in cqs.yaml returns what it expects.", tab="checks")

    # graph shape
    rel = [(f["s"], f["o"]) for f in facts if f["ent"] and f["s"] in ents and f["o"] in ents]
    linked = {x for pair in rel for x in pair}
    comps = _components(list(linked), rel)
    if comps:
        big = len(comps[0])
        add("info", f"{len(comps)} connected groups; the largest holds {big} of {len(linked)} linked entities",
            "Groups that are not connected to the rest often mean a missing relation between two parts of the "
            "material, or an entity that was not joined to its other name.",
            [x for comp in comps[1:6] for x in comp[:3]], "graph")
    lonely = [e["id"] for e in d["entities"] if e["deg"] == 0]
    if lonely:
        add("info", f"{len(lonely)} entities have no link to another entity",
            "They carry only literal facts (title, status, dates) or nothing at all. Normal for commits and people; "
            "worth a look for components and concepts.",
            sorted(lonely, key=lambda i: ents[i]["cls"]), "graph")
    empty = [e["id"] for e in d["entities"] if e["facts"] == 0]
    if empty:
        add("warn", f"{len(empty)} entities have no live fact at all",
            "Created by a fact that was later retracted or merged away; they show in search but say nothing.",
            empty, "graph")
    hubs = sorted((e for e in d["entities"] if e["deg"]), key=lambda e: -e["deg"])[:5]
    if hubs:
        add("info", "Most connected: " + ", ".join(f"{name(e['id'])} ({e['deg']})" for e in hubs),
            "Hubs are what most questions will pass through; check their facts first.", [e["id"] for e in hubs],
            "graph")

    # names
    by_norm = defaultdict(list)
    for e in d["entities"]:
        by_norm[re.sub(r"[\W_]+", "", (e["label"] or e["key"] or "").lower())].append(e)
    dup = [g for k, g in by_norm.items() if k and len(g) > 1]
    if dup:
        ex = "; ".join(" / ".join(f"{x['cls']}:{x['key'] or x['label']}" for x in g) for g in dup[:4])
        add("warn", f"{len(dup)} names appear as more than one entity", f"Same name after removing case and "
            f"punctuation: {ex}. Either a missed merge or one name for two kinds of thing.",
            [x["id"] for g in dup for x in g], "graph")
    idents = [e["id"] for e in d["entities"] if not e["key"] and _IDENT.match(e["label"] or "")]
    if idents:
        add("warn", f"{len(idents)} entities are named by a code identifier",
            "Names like `g_port` or `d_yf` usually come from diagram node IDs or variables instead of their labels.",
            idents, "graph")

    # evidence strength
    s1 = [f for f in facts if f["origin"] == "s1"]
    if s1:
        near = [f for f in s1 if f["rank"] is not None and f["rank"] < d["meta"]["support_min"] + NEAR_THRESHOLD]
        if near:
            add("warn", f"{len(near)} model-extracted facts passed the support check by less than {NEAR_THRESHOLD}",
                f"P(yes) between {d['meta']['support_min']} and {d['meta']['support_min'] + NEAR_THRESHOLD:.2f}. These are "
                "the accepted facts most likely to be wrong; read their quotes first.", [f["s"] for f in near], "facts")
        single = sum(1 for f in s1 if len({e["src"] for e in f["ev"]}) <= 1)
        add("info", f"{len(s1)} of {len(facts)} facts come from the model (S1); {single} rest on one document",
            "S0 facts come from deterministic mappers. A fact stated in two documents is corroborated; one quote "
            "is enough for the gate but weaker for a reviewer.", tab="facts")

    # schema use
    unused = [p["name"] for p in d["predicates"] if not p["live"]]
    if unused:
        add("info", f"{len(unused)} of {len(d['predicates'])} predicates are never used",
            "Unused: " + ", ".join(unused[:15]) + ". Either the material does not state them, or the extractor "
            "misses them (check the refused candidates for those predicates).", tab="schema")
    no_ents = [c["name"] for c in d["classes"] if not c["entities"]]
    if no_ents:
        add("info", f"{len(no_ents)} {'class has' if len(no_ents) == 1 else 'classes have'} no entities", ", ".join(no_ents) + ".", tab="schema")
    foreign = [c["name"] for c in d["classes"] if c["description"] == "(not in schema.yaml)"]
    if foreign:
        add("bad", f"Store holds classes the schema does not define: {', '.join(foreign)}",
            "The store was built with another schema; open it with its own --domain.", tab="schema")

    # sources
    silent = [s for s in d["sources"] if not s["facts"]]
    if silent:
        add("warn" if len(silent) > len(d["sources"]) / 3 else "info",
            f"{len(silent)} of {len(d['sources'])} sources contributed no accepted fact",
            "Examples: " + ", ".join(s["name"] for s in silent[:8]) + ". Look at their refusals, or at whether "
            "the schema covers what they talk about.", tab="sources")

    # refusals and review backlog
    if d["refused_total"]:
        top = d["refused"][0]
        add("info", f"{d['refused_total']} candidates refused; most often `{top['reason']}` ({top['count']})",
            "Refusals protect precision; a large group with good quotes points at a schema or prompt gap.",
            tab="refused")
    pend = d["refused_review_status"].get("pending", 0)
    pm = [m for m in d["merges"] if m["status"] == "pending"]
    if pend or pm:
        add("info", f"Review backlog: {pend} refused candidates and {len(pm)} merge proposals pending",
            "`owler review list` shows them; accepting one re-runs every check.", tab="refused")
    for h in d["hints"]:                                          # the ingestion report's own diagnoses
        head, _, rest = h.partition(". ")
        add("info", head.rstrip(".") , rest or "From `owler report`.", tab="refused")

    order = {"bad": 0, "warn": 1, "info": 2, "good": 3}
    return sorted(out, key=lambda x: order[x["level"]])


def fingerprint(eng: Store, checks: bool = True) -> str:
    """Everything the page shows: the graph-check fingerprint (schema, shapes_extra.ttl, accepted reviews), every
    write to assertions, proposals, sources and entities, cqs.yaml, the check mode and the page template. Equal
    fingerprint, equal page; `--if-needed` skips the rebuild then."""
    import hashlib

    q = eng.conn.execute
    rows = [q("SELECT count(*), max(recorded_at), max(retracted_at), count(*) FILTER (WHERE status='accepted') "
              "FROM assertion").fetchone(),
            q("SELECT count(*), max(created_at), max(decided_at), count(*) FILTER (WHERE status='pending') "
              "FROM proposal").fetchone(),
            q("SELECT count(*), max(ingested_at) FROM source").fetchone(),
            q("SELECT count(*), max(created_at) FROM entity").fetchone(),
            q("SELECT count(*) FROM alias").fetchone(),
            q("SELECT count(*) FROM evidence").fetchone()]
    cqs = eng.cfg.domain / "cqs.yaml"
    tpl = resources.files("owler").joinpath("dashboard.html").read_text()
    parts = [query.graph_fingerprint(eng), *(str(tuple(r)) for r in rows), cqs.read_text() if cqs.exists() else "",
             str(checks), hashlib.sha256(tpl.encode()).hexdigest()]
    return hashlib.sha256("\x1f".join(parts).encode()).hexdigest()[:16]


_FP = re.compile(r'<meta name="owler-fingerprint" content="([0-9a-f]+)">')
_CHECKS = re.compile(r'<meta name="owler-checks" content="(yes|no)">')


def page_fingerprint(path: Path) -> str | None:
    """The fingerprint stamped into a page this module wrote, or None."""
    try:
        with path.open(encoding="utf-8") as f:
            m = _FP.search(f.read(4096))
    except OSError:
        return None
    return m.group(1) if m else None


def page_checks(path: Path) -> bool | None:
    """Whether a page this module wrote was built with checks (None: no such page, or one from before the tag)."""
    try:
        with path.open(encoding="utf-8") as f:
            m = _CHECKS.search(f.read(4096))
    except OSError:
        return None
    return (m.group(1) == "yes") if m else None


def write(eng: Store, out: Path, checks: bool = True, limit: int = 2000, if_needed: bool = False) -> dict:
    """Build the page and write it to OUT (never into the store). With if_needed, skip when OUT already shows
    this exact store state."""
    fp = fingerprint(eng, checks)
    if if_needed and page_fingerprint(out) == fp:
        return {"written": str(out), "skipped": True, "fingerprint": fp}
    data = build(eng, checks=checks, limit=limit)
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_name(out.name + ".tmp")
    tmp.write_text(to_html(data, fingerprint=fp, checks=checks), encoding="utf-8")
    tmp.replace(out)                      # a browser reloading mid-write never sees half a page
    return {"written": str(out), "skipped": False, "fingerprint": fp, "entities": len(data["entities"]),
            "facts": len(data["facts"]), "insights": len(data["insights"]),
            "provenance_completeness": data["provenance"]["completeness"], "errors": data["errors"]}


def to_html(data: dict, title: str | None = None, fingerprint: str = "", checks: bool = True) -> str:
    tpl = resources.files("owler").joinpath("dashboard.html").read_text()
    blob = json.dumps(data, ensure_ascii=False, default=str).replace("</", "<\\/")
    t = title or f"Owler · {data['meta']['home']}"
    t = t.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    return (tpl.replace("__FINGERPRINT__", fingerprint).replace("__CHECKS__", "yes" if checks else "no")
            .replace("__TITLE__", t).replace("__DATA__", blob))
