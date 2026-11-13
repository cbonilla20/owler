"""Contradictions and stale documents across sources (decision 60, scenario S8). Read-only.

Three kinds, each with the quotes on both sides:

- `negated`: an accepted fact that another passage explicitly denies ("X does not depend on Y"). Denials are kept by
  the modality filter as `non_factual:negated` refusals; here they are matched to live facts by key or alias.
- `superseded_source`: an accepted fact whose only evidence is a document that a newer document replaces (a
  predicate mapped to `dcterms:replaces`, e.g. `supersedes`). Facts about the document itself (its title, status,
  what it affects) stay true as history and are not reported. What the replacing documents state for the same
  subject and predicate is shown as `newer`; the verdict is `changed` when they state something else for it, `not
  restated` when they say nothing (the fact may still hold: a reviewer confirms or retracts it).
- `one_value_conflict`: a one-value (functional) predicate with two live values.

Documents are known through each source kind's `doc_entity` mapper. Nothing is changed: a reviewer decides.
"""

from __future__ import annotations

import json

from .align import norm_alias
from .engine import Engine, load_mappers

LIVE = "a.status='accepted' AND a.retracted_at IS NULL"
REPLACES = "dcterms:replaces"


def _documents(eng: Engine) -> dict[str, str]:
    """source id -> entity id of the document it defines (via the source kind's doc_entity mapper)."""
    mappers = load_mappers(eng.cfg.domain)
    out = {}
    for s in eng.conn.execute("SELECT id, uri, kind FROM source WHERE namespace=?", (eng.cfg.namespace,)).fetchall():
        spec = eng.schema.sources.get(s["kind"])
        fn = getattr(mappers, spec.doc_entity, None) if spec and spec.doc_entity else None
        if not fn:
            continue
        first = eng.conn.execute("SELECT text FROM chunk WHERE source_id=? ORDER BY ord LIMIT 1", (s["id"],)).fetchone()
        ref = fn(s["uri"], first["text"]) if first else None
        eid = _entity(eng, ref.cls, ref.key, ref.label) if ref else None
        if eid:
            out[s["id"]] = eid
    return out


def _entity(eng: Engine, cls: str, key: str | None, label: str | None) -> str | None:
    """Existing entity by exact key or normalised alias; never by embedding (a report must not guess)."""
    if cls not in eng.schema.classes:
        return None
    k = eng.schema.normalize_key(cls, key or label or "") if (key or label) else None
    if k:
        r = eng.conn.execute("SELECT id FROM entity WHERE namespace=? AND class=? AND canonical_key=?",
                             (eng.cfg.namespace, cls, k)).fetchone()
        if r:
            return r["id"]
    rows = eng.conn.execute("SELECT DISTINCT e.id FROM alias a JOIN entity e ON e.id=a.entity_id "
                            "WHERE e.namespace=? AND e.class=? AND a.norm=?",
                            (eng.cfg.namespace, cls, norm_alias(label or key or ""))).fetchall()
    return rows[0]["id"] if len(rows) == 1 else None


def _name(eng: Engine, eid: str) -> str:
    r = eng.conn.execute("SELECT class, coalesce(canonical_key, label) n FROM entity WHERE id=?", (eid,)).fetchone()
    return f"{r['class']}:{r['n']}" if r else eid


def _evidence(eng: Engine, aid: str, docs: dict) -> list[dict]:
    rows = eng.conn.execute("SELECT v.source_id, v.quote, s.uri FROM evidence v JOIN source s ON s.id=v.source_id "
                            "WHERE v.assertion_id=?", (aid,)).fetchall()
    return [{"source": r["uri"], "quote": r["quote"],
             "document": _name(eng, docs[r["source_id"]]) if r["source_id"] in docs else None,
             "_source_id": r["source_id"]} for r in rows]


def _clean(ev: list[dict]) -> list[dict]:
    return [{k: v for k, v in e.items() if not k.startswith("_")} for e in ev]


def _fact(eng: Engine, a) -> dict:
    o = _name(eng, a["object"]) if a["object_is_entity"] else a["object"]
    return {"subject": _name(eng, a["subject"]), "predicate": a["predicate"], "object": o, "assertion_id": a["id"]}


def _replaced_by(eng: Engine) -> dict[str, set[str]]:
    """entity -> every entity that replaces it, directly or down the chain."""
    preds = [p for p, d in eng.schema.predicates.items() if d.same_as == REPLACES]
    direct: dict[str, set[str]] = {}
    for p in preds:
        for a in eng.conn.execute(f"SELECT subject, object FROM assertion a WHERE predicate=? AND object_is_entity "
                                  f"AND {LIVE}", (p,)).fetchall():
            direct.setdefault(a["object"], set()).add(a["subject"])
    out = {}
    for old, newer in direct.items():
        seen, todo = set(), list(newer)
        while todo:
            n = todo.pop()
            if n not in seen and n != old:
                seen.add(n)
                todo += direct.get(n, ())
        out[old] = seen
    return out


def find(eng: Engine, limit: int = 200) -> dict:
    docs = _documents(eng)
    replaced = _replaced_by(eng)
    doc_entities = set(docs.values())
    out: list[dict] = []

    # 1. negated: a live fact another passage denies
    for p in eng.conn.execute("SELECT id, payload, status FROM proposal WHERE kind='quarantine' AND namespace=? "
                              "AND payload LIKE '%non_factual:negated%' AND status <> 'accepted'",
                              (eng.cfg.namespace,)).fetchall():
        d = json.loads(p["payload"])
        if not isinstance(d.get("object"), dict):
            continue
        s = _entity(eng, d["subject"]["cls"], d["subject"].get("key"), d["subject"].get("label"))
        o = _entity(eng, d["object"]["cls"], d["object"].get("key"), d["object"].get("label"))
        if not (s and o) or s == o:
            continue
        for a in eng.conn.execute(f"SELECT * FROM assertion a WHERE subject=? AND predicate=? AND object=? "
                                  f"AND object_is_entity AND {LIVE}", (s, d["predicate"], o)).fetchall():
            ev = _evidence(eng, a["id"], docs)
            src = eng.conn.execute("SELECT s.id, s.uri FROM chunk c JOIN source s ON s.id=c.source_id WHERE c.id=?",
                                   (d["chunk_id"],)).fetchone()
            denier = docs.get(src["id"]) if src else None
            stated_docs = {docs.get(e["_source_id"]) for e in ev} - {None}
            if denier and stated_docs and all(denier in replaced.get(x, ()) for x in stated_docs):
                verdict = "denied by a newer document"
            elif denier and any(x in replaced.get(denier, ()) for x in stated_docs):
                verdict = "the denial is in an older, replaced document"
            else:
                verdict = "order unknown"
            out.append({"kind": "negated", **_fact(eng, a), "stated": _clean(ev), "verdict": verdict,
                        "denied": {"source": src["uri"] if src else None, "quote": d.get("quote"),
                                   "document": _name(eng, denier) if denier else None, "proposal": p["id"]}})

    # 2. superseded_source: every piece of evidence comes from a replaced document
    for a in eng.conn.execute(f"SELECT * FROM assertion a WHERE a.namespace=? AND {LIVE}",
                              (eng.cfg.namespace,)).fetchall():
        if a["subject"] in doc_entities or (a["object_is_entity"] and a["object"] in doc_entities):
            continue                                             # about a document: history, still true
        ev = _evidence(eng, a["id"], docs)
        olds = [docs.get(e["_source_id"]) for e in ev]
        if not ev or not all(x in replaced for x in olds):
            continue
        newer_docs = set.intersection(*(replaced[x] for x in olds))
        newer_sources = [s for s, e in docs.items() if e in newer_docs]
        newer = []
        if newer_sources:
            ph = ",".join("?" * len(newer_sources))
            for b in eng.conn.execute(
                    f"SELECT DISTINCT a.* FROM assertion a JOIN evidence v ON v.assertion_id=a.id WHERE a.subject=? "
                    f"AND a.predicate=? AND a.id<>? AND v.source_id IN ({ph}) AND {LIVE}",
                    (a["subject"], a["predicate"], a["id"], *newer_sources)).fetchall():
                newer.append({**_fact(eng, b), "evidence": _clean(_evidence(eng, b["id"], docs))})
        out.append({"kind": "superseded_source", **_fact(eng, a), "stated": _clean(ev),
                    "replaced_by": sorted(_name(eng, x) for x in newer_docs), "newer": newer,
                    "verdict": "changed" if newer else "not restated"})

    # 3. one_value_conflict: two live values of a functional predicate
    funcs = [p for p, d in eng.schema.predicates.items() if d.functional]
    if funcs:
        ph = ",".join("?" * len(funcs))
        for g in eng.conn.execute(
                f"SELECT subject, predicate FROM assertion a WHERE a.namespace=? AND predicate IN ({ph}) AND {LIVE} "
                f"GROUP BY subject, predicate HAVING count(DISTINCT object) > 1",
                (eng.cfg.namespace, *funcs)).fetchall():
            vals = [{**_fact(eng, a), "evidence": _clean(_evidence(eng, a["id"], docs))} for a in eng.conn.execute(
                f"SELECT * FROM assertion a WHERE subject=? AND predicate=? AND {LIVE} ORDER BY id",
                (g["subject"], g["predicate"])).fetchall()]
            out.append({"kind": "one_value_conflict", "subject": _name(eng, g["subject"]),
                        "predicate": g["predicate"], "values": vals})

    by_kind: dict[str, int] = {}
    for c in out:
        by_kind[c["kind"]] = by_kind.get(c["kind"], 0) + 1
    return {"contradictions": len(out), "by_kind": by_kind, "results": out[:limit]}
