"""Ingestion report: what a store accepted, what it refused and why, with hints for a new project or domain.

`owler report` reads the store only. It answers the questions a first run on new material raises:
- Which facts did the model (S1) add, with the quote and the file each comes from?
- Which candidates were refused, grouped by reason, with examples?
- What do the refusals say about the fit between the schema, the extractor and the material?
"""

from __future__ import annotations

import json
import re
from collections import Counter, defaultdict

from . import thresholds as th
from .evidence import code_location
from .store import Store

_IDENT = re.compile(r"^[a-z][a-z0-9]*(?:_[a-z0-9]+)+$")          # g_port, d_yf: code or diagram identifiers


def _ref(d) -> str:
    if isinstance(d, str):
        return repr(d) if len(d) < 60 else repr(d[:57] + "...")
    return f"{d.get('cls')}:{d.get('key') or d.get('label')}"


_AUX = re.compile(r"^(?:is|are|was|were|has|have|had|be|been)\s+")


def _norm_rel(s: str) -> str:
    s = re.sub(r"\s+", " ", (s or "").strip().lower().strip(".,;:"))
    return _AUX.sub("", s) or "?"


def _norm_kind(s: str) -> str:
    return re.sub(r"\s+", " ", (s or "").strip().lower()) or "?"


def suggestions(refused, examples: int = 3) -> dict:
    """Group discovery-mode refusals (reason schema_gap) into candidate predicates and classes, with evidence."""
    rel, kinds = defaultdict(list), defaultdict(list)
    for head, d, item in refused:
        if head != "schema_gap":
            continue
        g = d.get("gap") or {}
        if d["predicate"] == "other":
            rel[_norm_rel(g.get("relation"))].append((d, item))
        for side in ("subject", "object"):
            ref = d[side]
            if isinstance(ref, dict) and ref.get("cls") == "Other":
                kinds[_norm_kind(g.get(f"{side}_kind"))].append((ref.get("label"), item))
    preds = [{"relation": r, "count": len(v),
              "between": dict(Counter(f"{(d['gap'] or {}).get('subject_kind')} -> {(d['gap'] or {}).get('object_kind')}"
                                      for d, _ in v).most_common(3)),
              "examples": [i for _, i in v[:examples]]} for r, v in sorted(rel.items(), key=lambda kv: -len(kv[1]))]
    classes = [{"kind": k, "count": len(v), "names": list(dict.fromkeys(n for n, _ in v if n))[:8],
                "examples": [i for _, i in v[:examples]]} for k, v in sorted(kinds.items(), key=lambda kv: -len(kv[1]))]
    return {"predicates": preds, "classes": classes}


def _a(word: str) -> str:
    return ("an " if word[:1].lower() in "aeiou" else "a ") + word


def _src_name(uri: str) -> str:
    return uri.split("/")[-1].removeprefix("file:")


def build(eng: Store, examples: int = 5, sources: list[str] | None = None, source_ids: list[str] | None = None) -> dict:
    """Report over the whole store, the sources whose URI contains one of `sources`, or the given source ids."""
    c, ns = eng.conn, eng.cfg.namespace
    src_rows = c.execute("SELECT id, uri, kind FROM source WHERE namespace=?", (ns,)).fetchall()
    if sources:
        src_rows = [r for r in src_rows if any(s in r["uri"] for s in sources)]
    if source_ids is not None:
        src_rows = [r for r in src_rows if r["id"] in set(source_ids)]
    src = {r["id"]: r for r in src_rows}
    chunk_src = {r["id"]: r["source_id"] for r in c.execute("SELECT id, source_id FROM chunk")} if src else {}

    # ---- runs: chunks, model calls, candidates per source kind
    kinds: dict[str, Counter] = defaultdict(Counter)
    for r in c.execute("SELECT params, stats FROM run WHERE kind='ingest' AND stats IS NOT NULL"):
        p, s = json.loads(r["params"] or "{}"), json.loads(r["stats"] or "{}")
        if p.get("source_id") not in src:
            continue
        k = kinds[p.get("kind", "?")]
        k["sources"] += 1
        k["runs_with_call_counts"] += "s1_model_calls" in s or "s1_chunks" in s
        for key in ("chunks", "s1_chunks", "s1_model_calls", "s1_cache_hits", "candidates_s0", "candidates_s1",
                    "accepted", "quarantined", "duplicate_same_evidence", "merge_proposals", "s1_bad_output"):
            k[key] += s.get(key, 0)
        k["seconds"] += s.get("seconds", 0)

    # ---- accepted facts (live), with one quote and its file
    accepted, reviewed, by_origin = [], [], Counter()
    for a in c.execute(
            "SELECT a.id, a.origin, a.predicate, a.s1_rank, s.class sc, coalesce(s.canonical_key, s.label) sk, "
            "a.object_is_entity, o.class oc, coalesce(o.canonical_key, o.label) ok, a.object lit, "
            "(SELECT v.quote FROM evidence v WHERE v.assertion_id=a.id LIMIT 1) quote, "
            "(SELECT v.source_id FROM evidence v WHERE v.assertion_id=a.id LIMIT 1) sid, "
            "(SELECT v.anchor FROM evidence v WHERE v.assertion_id=a.id LIMIT 1) anchor "
            "FROM assertion a JOIN entity s ON s.id=a.subject LEFT JOIN entity o ON o.id=a.object AND a.object_is_entity "
            "WHERE a.namespace=? AND a.status='accepted' AND a.retracted_at IS NULL", (ns,)):
        if a["sid"] not in src:
            continue
        by_origin[a["origin"]] += 1
        if a["origin"] in ("s1", "review"):
            obj = f"{a['oc']}:{a['ok']}" if a["object_is_entity"] else repr(a["lit"])
            (accepted if a["origin"] == "s1" else reviewed).append({"fact": f"{a['sc']}:{a['sk']} {a['predicate']} {obj}", "names": [a["sk"], a["ok"]], "rank": round(a["s1_rank"], 2)
                             if a["s1_rank"] is not None else None, "quote": a["quote"],
                             "source": code_location(src[a["sid"]]["uri"], json.loads(a["anchor"] or "{}"))
                             or _src_name(src[a["sid"]]["uri"]), "assertion_id": a["id"]})
    accepted.sort(key=lambda x: (x["source"], x["fact"]))
    reviewed.sort(key=lambda x: (x["source"], x["fact"]))

    # ---- refused candidates, grouped by reason
    refused, groups = [], defaultdict(list)
    other, decided = Counter(), Counter()
    for r in c.execute("SELECT kind, payload, status FROM proposal WHERE namespace=?", (ns,)):
        d = json.loads(r["payload"])
        if r["kind"] != "quarantine":
            other[f"{r['kind']} ({r['status']})"] += 1
            continue
        decided[r["status"]] += 1
        sid = chunk_src.get(d.get("chunk_id"))
        if sid not in src:
            continue
        reason = d["reason"]
        head = reason.split(":")[0]
        detail = reason.split(":", 1)[1].strip() if ":" in reason else ""
        item = {"candidate": f"{_ref(d['subject'])} {d['predicate']} {_ref(d['object'])}", "predicate": d["predicate"],
                "detail": detail,
                "origin": d.get("origin"), "rank": round(d["s1_rank"], 2) if d.get("s1_rank") is not None else None,
                "quote": (d.get("quote") or "")[:160], "source": _src_name(src[sid]["uri"]), "status": r["status"]}
        refused.append((head, d, item))
        groups[head].append(item)
    reasons = []
    for head, items in sorted(groups.items(), key=lambda kv: -len(kv[1])):
        details = Counter(i["detail"] for i in items if i["detail"])
        reasons.append({"reason": head, "count": len(items),
                        "by_predicate": dict(Counter(i["predicate"] for i in items).most_common()),
                        "top_details": [{"detail": k, "count": v} for k, v in details.most_common(3)],
                        "examples": items[:examples]})

    hints = _hints(eng, kinds, accepted, refused)
    sugg = suggestions(refused, examples)
    n_gap = sum(1 for h, _, _ in refused if h == "schema_gap")
    if n_gap:
        top = ", ".join(f"'{p['relation']}' ({p['count']})" for p in sugg["predicates"][:3])
        topk = ", ".join(f"'{c['kind']}' ({c['count']})" for c in sugg["classes"][:3])
        hints.insert(0, f"Discovery: {n_gap} candidates had no fitting predicate or class. Most frequent relations: "
                        f"{top or 'none'}; kinds of thing: {topk or 'none'}. See 'Possible schema additions'.")
    s1 = sum((k for k in kinds.values()), Counter())
    counted = s1["runs_with_call_counts"] == s1["sources"]
    return {
        "scope": {"sources": len(src), "filter": sources or None},
        "by_source_kind": {k: dict(v) for k, v in sorted(kinds.items())},
        "totals": {"accepted_live": dict(by_origin), "accepted_s1": len(accepted), "refused": len(refused),
                   "s1_model_calls": s1["s1_model_calls"] if counted else None, "s1_candidates": s1["candidates_s1"],
                   "other_proposals": dict(other), "refused_review_status": dict(decided)},
        "accepted_s1": accepted,
        "accepted_by_review": reviewed,
        "refused_by_reason": reasons,
        "hints": hints,
        "schema_suggestions": sugg,
        "thresholds": th.table(eng.cfg, eng.schema),
    }


def _hints(eng: Store, kinds, accepted, refused) -> list[str]:
    """Plain-language diagnoses from the counts. Each names the evidence that triggered it."""
    out, sc = [], eng.schema
    s1 = sum((k for k in kinds.values()), Counter())
    cands, chunks = s1["candidates_s1"], s1["s1_chunks"]
    if chunks:
        rate = cands / chunks
        if rate < 0.25:
            out.append(f"Low extraction yield: {cands} S1 candidates from {chunks} chunks ({rate:.2f} per chunk). The "
                       "material may not state the schema's relations, or the extractor misses them; read a few chunks.")
    if cands:
        kept = len(accepted) / cands
        if kept < 0.3:
            out.append(f"Only {len(accepted)} of {cands} S1 candidates were accepted ({kept:.0%}). See the reasons below.")
    dom = Counter()
    for head, d, _ in refused:
        if head == "gate" and d["reason"].startswith("gate: domain"):
            dom[(d["predicate"], d["subject"].get("cls"))] += 1
    for (p, cls), n in dom.most_common(3):
        if n >= 5 and p in sc.predicates:
            out.append(f"Schema fit: `{p}` was proposed {n} times with {_a(cls)} subject, but its domain is "
                       f"{sc.predicates[p].domains()}. The material talks about this relation for {cls}; consider a "
                       "predicate for it, or check that the material has the entities the domain expects.")
    nq = sum(1 for h, _, _ in refused if h == "quote_not_in_source")
    if cands and nq / cands >= 0.1:
        out.append(f"{nq} S1 candidates ({nq / cands:.0%}) had a quote that is not in the text: the extractor "
                   "paraphrases. Those facts are lost, not wrong.")
    unkeyed = Counter(d["reason"].split(":")[1] for h, d, _ in refused if h == "unkeyed_for_keyed_class")
    for cls, n in unkeyed.most_common(2):
        pat = sc.classes[cls].key_pattern if cls in sc.classes else "?"
        out.append(f"{n} candidates named {_a(cls)} without a key matching {pat}; the material names them another way.")
    invented = Counter()
    for _, d, _ in refused:
        for ref in (d["subject"], d["object"]):
            if isinstance(ref, dict) and ref.get("key") and d.get("origin") == "s1" and d.get("quote") \
                    and ref.get("cls") in sc.classes and sc.classes[ref["cls"]].key_pattern \
                    and ref["key"].lower() not in d["quote"].lower():
                invented[ref["cls"]] += 1
    for cls, n in invented.most_common(2):
        if n >= 3:
            out.append(f"{n} refused S1 candidates carry {_a(cls)} key that is not in their quote: the extractor invents "
                       "identifiers (e.g. issue numbers for changelog lines).")
    idents = [a for a in accepted if any(n and _IDENT.match(n) for n in a["names"])]
    if idents:
        out.append(f"{len(idents)} accepted facts use code-like identifiers as entity names (e.g. {idents[0]['fact']}). "
                   "Diagram node IDs or variable names were taken instead of their labels.")
    by_src = Counter(a["source"] for a in accepted)
    if accepted and by_src.most_common(1)[0][1] / len(accepted) >= 0.8 and len(by_src) == 1:
        out.append(f"All accepted S1 facts come from one file ({by_src.most_common(1)[0][0]}).")
    return out


def to_markdown(r: dict) -> str:
    t, L = r["totals"], []
    L.append("# Owler ingestion report\n")
    L.append(f"Sources: {r['scope']['sources']}. Accepted (live): {t['accepted_live']}. "
             f"S1: {t['s1_model_calls'] if t['s1_model_calls'] is not None else 'unknown (runs before call counting)'} model calls -> {t['s1_candidates']} candidates -> {t['accepted_s1']} accepted. "
             f"Refused: {t['refused']}. Other proposals: {t['other_proposals'] or 'none'}.\n")
    L.append("## By source kind\n")
    L.append("| Kind | Sources | Chunks | S0 candidates | S1 candidates | S1 calls | Accepted | Refused | Seconds |")
    L.append("|---|---|---|---|---|---|---|---|---|")
    for k, v in r["by_source_kind"].items():
        L.append(f"| {k} | {v.get('sources', 0)} | {v.get('chunks', 0)} | {v.get('candidates_s0', 0)} | "
                 f"{v.get('candidates_s1', 0)} | {v.get('s1_model_calls', 0) if v.get('runs_with_call_counts') == v.get('sources') else 'n/a'} | {v.get('accepted', 0)} | "
                 f"{v.get('quarantined', 0)} | {round(v.get('seconds', 0))} |")
    if r.get("thresholds"):
        L.append("\n## Thresholds in effect\n")
        L.append(f"{th.describe(r['thresholds'])}\n")
    L.append("\n## What to look at\n")
    L += [f"- {h}" for h in r["hints"]] or ["- Nothing unusual in the counts."]
    sg = r.get("schema_suggestions") or {}
    if sg.get("predicates") or sg.get("classes"):
        L.append("\n## Possible schema additions (discovery)\n")
        L.append("Relations and kinds of thing the extractor found but the schema cannot hold. Each count is a refused "
                 "candidate with a verbatim quote; add the useful ones to schema.yaml, then `owler review correct` or re-ingest.\n")
        if sg["predicates"]:
            L.append("| Relation | Candidates | Between | Example |")
            L.append("|---|---|---|---|")
            for p in sg["predicates"][:15]:
                ex = p["examples"][0] if p["examples"] else {}
                q = (ex.get("quote") or "").replace("|", "\\|").replace("\n", " ")[:80]
                L.append(f"| {p['relation']} | {p['count']} | {', '.join(p['between'])} | `{ex.get('candidate', '')}`: {q} |")
        if sg["classes"]:
            L.append("\n| Kind of thing | Mentions | Names |")
            L.append("|---|---|---|")
            for c in sg["classes"][:15]:
                L.append(f"| {c['kind']} | {c['count']} | {', '.join(c['names'])} |")
    L.append(f"\n## Accepted S1 facts ({len(r['accepted_s1'])})\n")
    if r["accepted_s1"]:
        L.append("| Fact | P(yes) | Quote | File |")
        L.append("|---|---|---|---|")
        for a in r["accepted_s1"]:
            q = (a["quote"] or "").replace("|", "\\|").replace("\n", " ")[:100]
            L.append(f"| `{a['fact']}` | {a['rank']} | {q} | {a['source']} |")
    if r.get("accepted_by_review"):
        L.append(f"\n## Accepted after review ({len(r['accepted_by_review'])})\n")
        L.append("Refused candidates a reviewer corrected (class, predicate, name or quote); every check ran again.\n")
        L.append("| Fact | Quote | File |")
        L.append("|---|---|---|")
        for a in r["accepted_by_review"]:
            q = (a["quote"] or "").replace("|", "\\|").replace("\n", " ")[:100]
            L.append(f"| `{a['fact']}` | {q} | {a['source']} |")
    L.append(f"\n## Refused, by reason (review status: {r['totals'].get('refused_review_status') or 'none'})\n")
    for g in r["refused_by_reason"]:
        L.append(f"### {g['reason']} ({g['count']})\n")
        L.append("By predicate: " + ", ".join(f"{k} {v}" for k, v in g["by_predicate"].items()) + ".")
        if g["top_details"]:
            L.append("Most common: " + "; ".join(f"{d['detail']} ({d['count']})" for d in g["top_details"]) + ".")
        L.append("")
        for e in g["examples"]:
            q = e["quote"].replace("\n", " ")[:110]
            rk = f", P(yes) {e['rank']}" if e["rank"] is not None else ""
            L.append(f"- `{e['candidate']}` ({e['source']}{rk}): \"{q}\"")
        L.append("")
    L.append("Review the refused candidates with `owler review list`; accept the ones that are right.")
    return "\n".join(L) + "\n"
