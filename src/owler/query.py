"""Read side: search, entity view, evidence, SPARQL, competency questions, verify, export."""

from __future__ import annotations

import json
import re
from pathlib import Path

import yaml
from rdflib import Dataset, Graph, Literal, URIRef
from rdflib.namespace import RDF, RDFS, XSD

from . import media
from .evidence import Verifier, code_location, read_verified
from .schema import VOCAB, O, ent_iri, vocab_iri
from .sources import chunk_text_from_locator
from .store import Store

LIVE = ("a.status='accepted' AND (CAST($t AS TIMESTAMP) IS NULL OR (a.recorded_at <= CAST($t AS TIMESTAMP) "
        "AND (a.retracted_at IS NULL OR a.retracted_at > CAST($t AS TIMESTAMP)))) "
        "AND (CAST($t AS TIMESTAMP) IS NOT NULL OR a.retracted_at IS NULL)")


def stats(eng: Store) -> dict:
    q = lambda sql: eng.conn.execute(sql).fetchone()[0]
    return {
        "sources": q("SELECT count(*) FROM source"), "chunks": q("SELECT count(*) FROM chunk"),
        "entities": q("SELECT count(*) FROM entity"),
        "assertions": q("SELECT count(*) FROM assertion WHERE status='accepted' AND retracted_at IS NULL"),
        "by_origin": {r[0]: r[1] for r in eng.conn.execute(
            "SELECT origin, count(*) FROM assertion WHERE status='accepted' GROUP BY origin")},
        "proposals_pending": q("SELECT count(*) FROM proposal WHERE status='pending'"),
        "schema_version": eng.schema.version,
        "graph_check": graph_check_state(eng),
    }


def _ev_for(eng: Store, assertion_id: str, limit: int = 3) -> list[dict]:
    rows = eng.conn.execute(
        "SELECT v.id, v.quote, v.anchor_type, v.anchor, s.uri, s.sha256, c.locator FROM evidence v "
        "JOIN source s ON s.id=v.source_id LEFT JOIN chunk c ON c.id=v.chunk_id "
        "WHERE v.assertion_id=? LIMIT ?", (assertion_id, limit)).fetchall()
    out = []
    for r in rows:
        anchor = json.loads(r["anchor"])
        d = {"evidence_id": r["id"], "source": r["uri"], "sha256": r["sha256"], "anchor_type": r["anchor_type"],
             "anchor": anchor, "quote": r["quote"]}
        loc = code_location(r["uri"], anchor) or (media.location(json.loads(r["locator"]), anchor, r["quote"])
                                                   if r["locator"] else None)
        if loc:
            d["location"] = loc            # path:lines @ commit (decision 89); page, sheet!row, slide, time (111)
        out.append(d)
    return out


def search(eng: Store, text: str, cls: str | None = None, k: int = 5) -> dict:
    hits: dict[str, dict] = {}
    # 1) exact key / alias
    from .align import norm_alias
    for r in eng.conn.execute(
        "SELECT DISTINCT e.id FROM alias a JOIN entity e ON e.id=a.entity_id WHERE a.norm=? AND e.namespace=?",
        (norm_alias(text), eng.cfg.namespace)):
        hits[r["id"]] = {"score": 1.0, "via": "alias"}
    # 2) vector over entity labels (brute-force cosine in DuckDB)
    vec = eng.embedder.embed([text])[0]
    for r in eng.conn.execute(
        f"SELECT id, array_cosine_distance(embedding, CAST(? AS FLOAT[{eng.embedder.dim}])) AS d FROM entity "
        "WHERE namespace=? AND embedding IS NOT NULL ORDER BY d LIMIT ?", (vec, eng.cfg.namespace, k * 2)):
        sc = 1 - r["d"]
        if r["id"] not in hits or hits[r["id"]]["score"] < sc:
            hits[r["id"]] = {"score": round(sc, 3), "via": "vector"}
    # 3) keyword match over chunks -> entities that have evidence there (no extension needed)
    toks = [t.lower() for t in re.findall(r"[A-Za-z0-9_#\-]{3,}", text)][:12]
    snippets = []
    if toks:
        score = " + ".join("CASE WHEN contains(lower(text), ?) THEN 1 ELSE 0 END" for _ in toks)
        for r in eng.conn.execute(
            f"SELECT id, text, ({score}) AS sc FROM chunk WHERE ({score}) > 0 ORDER BY sc DESC LIMIT ?",
            (*toks, *toks, k)):
            low = r["text"].lower()
            pos = min((low.find(t) for t in toks if t in low), default=0)
            snippets.append({"chunk_id": r["id"], "snippet": r["text"][max(0, pos - 40): pos + 100].replace("\n", " ")})
            for e in eng.conn.execute(
                "SELECT DISTINCT a.subject AS id FROM evidence v JOIN assertion a ON a.id=v.assertion_id "
                "WHERE v.chunk_id=? AND a.status='accepted'", (r["id"],)):
                hits.setdefault(e["id"], {"score": 0.5, "via": "text"})
    out = []
    for eid, h in sorted(hits.items(), key=lambda kv: -kv[1]["score"]):
        e = eng.conn.execute("SELECT * FROM entity WHERE id=?", (eid,)).fetchone()
        if e and (cls is None or e["class"] == cls):
            out.append({"id": eid, "class": e["class"], "key": e["canonical_key"], "label": e["label"], **h})
        if len(out) >= k:
            break
    return {"query": text, "results": out, "text_hits": snippets}


def find_entity(eng: Store, ref: str, cls: str | None = None) -> dict | None:
    from .align import norm_alias
    ns = eng.cfg.namespace
    for sql, args in (
        ("SELECT * FROM entity WHERE id=?", (ref,)),
        ("SELECT * FROM entity WHERE namespace=? AND canonical_key=?", (ns, ref)),
        ("SELECT e.* FROM alias a JOIN entity e ON e.id=a.entity_id WHERE e.namespace=? AND a.norm=?", (ns, norm_alias(ref))),
    ):
        for r in eng.conn.execute(sql, args).fetchall():
            if cls is None or r["class"] == cls:
                return dict(r)
        if cls:
            nk = eng.schema.normalize_key(cls, ref) if cls in eng.schema.classes else None
            if nk:
                r = eng.conn.execute("SELECT * FROM entity WHERE namespace=? AND class=? AND canonical_key=?",
                                     (ns, cls, nk)).fetchone()
                if r:
                    return dict(r)
    return None


def entity_view(eng: Store, ref: str, cls: str | None = None, as_of: str | None = None,
                predicates: list[str] | None = None, classes: list[str] | None = None, depth: int = 1) -> dict:
    """One entity with its cited facts. `predicates` keeps only those verbs; `classes` keeps only facts whose other
    end is of those classes (literals are dropped then); `depth` > 1 adds the filtered neighbourhood (decision 85)."""
    e = find_entity(eng, ref, cls)
    if not e:
        return {"error": f"entity not found: {ref}"}

    def rows(where: str):
        return eng.conn.execute(
            f"SELECT a.*, o.class AS ocls, o.canonical_key AS okey, o.label AS olabel, s.class AS scls, "
            f"s.canonical_key AS skey, s.label AS slabel FROM assertion a "
            f"JOIN entity s ON s.id=a.subject LEFT JOIN entity o ON o.id=a.object AND a.object_is_entity "
            f"WHERE {where} AND {LIVE} ORDER BY a.predicate, a.recorded_at", {"t": as_of, "e": e["id"]}).fetchall()

    def fmt(a, outgoing: bool):
        d = {"assertion_id": a["id"], "predicate": a["predicate"], "kind": a["kind"], "origin": a["origin"],
             "s1_rank": a["s1_rank"], "valid_from": a["valid_from"], "recorded_at": a["recorded_at"],
             "evidence": _ev_for(eng, a["id"])}
        if outgoing:
            d["object"] = ({"id": a["object"], "class": a["ocls"], "key": a["okey"], "label": a["olabel"]}
                           if a["object_is_entity"] else a["object"])
        else:
            d["subject"] = {"id": a["subject"], "class": a["scls"], "key": a["skey"], "label": a["slabel"]}
            pdef = eng.schema.predicates.get(a["predicate"])
            if pdef and pdef.inverse:      # the reverse reading, e.g. hasPart for partOf (decision 83)
                d["inverse"] = pdef.inverse
        return d

    keep = None
    if classes:
        keep = {c for c in eng.schema.classes if any(x in classes for x in eng.schema.ancestors(c))} | set(classes)

    def wanted(a, other_cls) -> bool:
        return (not predicates or a["predicate"] in predicates) and (keep is None or other_cls in keep)

    names = [{"name": r["raw"], **({"lang": r["lang"]} if r["lang"] else {}), **({"code": True} if r["code"] else {})}
             for r in eng.conn.execute("SELECT raw, lang, code FROM alias WHERE entity_id=? ORDER BY raw",
                                       (e["id"],)).fetchall() if r["raw"] != e["label"]]
    out = {"entity": {"id": e["id"], "class": e["class"], "key": e["canonical_key"], "label": e["label"],
                      **({"aliases": names} if names else {})},
           "as_of": as_of,
           "outgoing": [fmt(a, True) for a in rows("a.subject=$e") if wanted(a, a["ocls"])],
           "incoming": [fmt(a, False) for a in rows("a.object=$e AND a.object_is_entity") if wanted(a, a["scls"])]}
    if predicates or classes:
        out["filters"] = {"predicates": predicates, "classes": classes}
    if depth > 1:
        from .graph import neighbourhood
        nb = neighbourhood(eng, e["id"], None, depth, predicates, classes, as_of)
        out["neighbourhood"] = {k: nb[k] for k in ("depth", "nodes", "edges", "truncated")}
    return out


SCOPES = ("quote", "section", "document")
DOC_CAP = 12000  # characters of document text returned per source


def _source_sections(eng: Store, source_id: str) -> list[dict] | None:
    """All chunks of one source, re-verified against the content-addressed blob and grouped into sections
    (consecutive chunks with the same heading slug). None when the blob or any chunk fails verification."""
    src = eng.conn.execute("SELECT sha256 FROM source WHERE id=?", (source_id,)).fetchone()
    text = read_verified(eng.cfg, src["sha256"])
    if text is None:
        return None
    out: list[dict] = []
    for c in eng.conn.execute("SELECT id, text, locator FROM chunk WHERE source_id=? ORDER BY ord", (source_id,)):
        loc = json.loads(c["locator"])
        if chunk_text_from_locator(text, loc) != c["text"]:
            return None
        slug = loc.get("slug")
        if out and slug is not None and out[-1]["section"] == slug:
            out[-1]["text"] += c["text"]
            out[-1]["chunk_ids"].append(c["id"])
        else:
            out.append({"section": slug, "text": c["text"], "chunk_ids": [c["id"]]})
    return out


def _capped(sections: list[dict], cap: int = DOC_CAP) -> tuple[list[dict], bool]:
    res, used = [], 0
    for s in sections:
        if used >= cap:
            return res, True
        t = s["text"][: cap - used]
        res.append({"section": s["section"], "text": t})
        used += len(t)
        if len(t) < len(s["text"]):
            return res, True
    return res, False


def evidence(eng: Store, assertion_id: str, context_chars: int = 0, scope: str = "quote") -> dict:
    """Evidence rows, re-verified. Extra verified source text, for the rationale around a fact:
    - context_chars > 0: that many characters on each side of the quote, inside its chunk (max 2000);
    - scope="section": the whole section (markdown heading) that holds the quote;
    - scope="document": every section of the source document (capped at DOC_CAP characters), so rationale in
      sections no fact points into (alternatives, consequences) is still reachable."""
    if scope not in SCOPES:
        return {"error": f"scope must be one of {list(SCOPES)}"}
    a = eng.conn.execute("SELECT * FROM assertion WHERE id=?", (assertion_id,)).fetchone()
    if not a:
        return {"error": f"assertion not found: {assertion_id}"}
    ev = _ev_for(eng, assertion_id, limit=50)
    n = max(0, min(int(context_chars), 2000))
    docs: dict[str, dict] = {}
    for v in ev:
        v["verified"] = _verify_evidence(eng, v["evidence_id"])
        if not v["verified"] or (not n and scope == "quote"):
            continue
        row = eng.conn.execute("SELECT v.quote, v.source_id, v.chunk_id, c.text FROM evidence v "
                               "JOIN chunk c ON c.id=v.chunk_id WHERE v.id=?", (v["evidence_id"],)).fetchone()
        if n:
            i = row["text"].find(row["quote"])
            v["context"] = row["text"][max(0, i - n): i + len(row["quote"]) + n] if i >= 0 else row["text"][: 2 * n]
        if scope == "quote":
            continue
        secs = _source_sections(eng, row["source_id"])
        if secs is None:
            v["verified"] = False
            continue
        if scope == "section":
            sec = next(s for s in secs if row["chunk_id"] in s["chunk_ids"])
            v["section"] = {"section": sec["section"], "text": sec["text"]}
        elif v["source"] not in docs:   # document text once per source, not once per evidence row
            body, cut = _capped(secs)
            docs[v["source"]] = {"source": v["source"], "sha256": v["sha256"], "sections": body, "truncated": cut}
    out = {"assertion": {k: a[k] for k in ("id", "subject", "predicate", "object", "kind", "status", "origin", "s1_rank")},
           "evidence": ev}
    if scope == "document":
        out["documents"] = list(docs.values())
    return out


def lineage(eng: Store, ref: str, predicate: str = "supersedes", with_text: bool = True,
            as_of: str | None = None) -> dict:
    """Follow a replaces-style predicate (default `supersedes`) both ways from one entity and return the whole chain,
    newest first. Each node has its title and status facts, what it replaces, what replaced it, and (with_text) the
    verified sections of the document that defines it: the rationale delta at every step, in one call."""
    pd = eng.schema.predicates.get(predicate)
    if pd is None:
        return {"error": f"unknown predicate: {predicate}"}
    start = find_entity(eng, ref)
    if not start:
        return {"error": f"entity not found: {ref}"}
    params = {"t": as_of, "p": predicate}

    def edges(col: str, other: str, eid: str) -> list[str]:
        return [r[0] for r in eng.conn.execute(
            f"SELECT a.{other} FROM assertion a WHERE a.{col}=$e AND a.predicate=$p AND a.object_is_entity AND {LIVE}",
            {**params, "e": eid})]

    seen, todo = {}, [start["id"]]
    while todo and len(seen) < 200:
        eid = todo.pop()
        if eid in seen:
            continue
        seen[eid] = {"replaces": edges("subject", "object", eid), "replaced_by": edges("object", "subject", eid)}
        todo += seen[eid]["replaces"] + seen[eid]["replaced_by"]

    # depth: number of `replaced_by` hops to a node that nothing replaces (0 = current)
    depth: dict[str, int] = {}

    def d(eid: str, stack=()) -> int:
        if eid not in depth:
            ups = [u for u in seen[eid]["replaced_by"] if u not in stack]
            depth[eid] = 0 if not ups else 1 + min(d(u, stack + (eid,)) for u in ups)
        return depth[eid]

    ents = {r["id"]: r for r in eng.conn.execute(
        f"SELECT id, class, canonical_key, label FROM entity WHERE id IN ({','.join('?' * len(seen))})", list(seen))}
    key = lambda i: ents[i]["canonical_key"] or ents[i]["label"]
    nodes = []
    for eid in sorted(seen, key=lambda i: (d(i), key(i))):
        facts = {}
        for a in eng.conn.execute(
                f"SELECT a.id, a.predicate, a.object FROM assertion a WHERE a.subject=$e AND NOT a.object_is_entity "
                f"AND a.predicate IN ('title','status') AND {LIVE}", {"t": as_of, "e": eid}):
            facts[a["predicate"]] = {"value": a["object"], "assertion_id": a["id"], "evidence": _ev_for(eng, a["id"], 1)}
        node = {"entity": {"id": eid, "class": ents[eid]["class"], "key": ents[eid]["canonical_key"],
                           "label": ents[eid]["label"]},
                "depth": d(eid), "current": not seen[eid]["replaced_by"], **facts,
                f"{predicate}": [key(i) for i in seen[eid]["replaces"]],
                f"{predicate}_by": [key(i) for i in seen[eid]["replaced_by"]]}
        if with_text:
            # the defining document: where the entity's own title/status (deterministic S0) facts come from
            src = eng.conn.execute(
                "SELECT v.source_id, s.uri, s.sha256 FROM assertion a JOIN evidence v ON v.assertion_id=a.id "
                "JOIN source s ON s.id=v.source_id WHERE a.subject=? AND a.status='accepted' "
                "ORDER BY (a.predicate='title') DESC, (a.origin='s0') DESC LIMIT 1", (eid,)).fetchone()
            if src:
                secs = _source_sections(eng, src["source_id"])
                if secs is None:
                    node["document"] = {"source": src["uri"], "verified": False}
                else:
                    body, cut = _capped(secs)
                    node["document"] = {"source": src["uri"], "sha256": src["sha256"], "verified": True,
                                        "sections": body, "truncated": cut}
        nodes.append(node)
    return {"start": key(start["id"]), "predicate": predicate, "as_of": as_of,
            "current": [n["entity"]["key"] or n["entity"]["label"] for n in nodes if n["current"]], "chain": nodes}


def _verify_evidence(eng: Store, evidence_id: str, ver: Verifier | None = None) -> bool:
    v = eng.conn.execute("SELECT v.*, s.sha256 sha, c.locator, c.text FROM evidence v "
                         "JOIN source s ON s.id=v.source_id JOIN chunk c ON c.id=v.chunk_id WHERE v.id=?",
                         (evidence_id,)).fetchone()
    return bool(v) and (ver or Verifier(eng.cfg)).check(v["sha"], v["locator"], v["text"], v["anchor_type"],
                                                       v["anchor"], v["quote"])


def verify(eng: Store) -> dict:
    ids = [r["id"] for r in eng.conn.execute("SELECT v.id FROM evidence v JOIN assertion a ON a.id=v.assertion_id "
                                              "WHERE a.status='accepted'")]
    ver = Verifier(eng.cfg)                           # each source blob is read once
    bad = [i for i in ids if not _verify_evidence(eng, i, ver)]
    no_ev = [r["id"] for r in eng.conn.execute(
        "SELECT a.id FROM assertion a WHERE a.status='accepted' AND NOT EXISTS (SELECT 1 FROM evidence v WHERE v.assertion_id=a.id)")]
    total = eng.conn.execute("SELECT count(*) FROM assertion WHERE status='accepted'").fetchone()[0]
    ok = total - len(set(no_ev)) - len({eng.conn.execute('SELECT assertion_id FROM evidence WHERE id=?', (b,)).fetchone()[0] for b in bad})
    return {"assertions": total, "evidence_rows": len(ids), "bad_evidence": bad[:20], "without_evidence": no_ev[:20],
            "provenance_completeness": round(ok / total, 4) if total else 1.0}


# ---- RDF projection (rdflib; derived from the DuckDB store) -----------------------------------------------

PROV, DCT = VOCAB["prov"], VOCAB["dcterms"]
SPARQL_NS = {"o": O, "rdfs": RDFS, "rdf": RDF, "xsd": XSD, **VOCAB}


def _ts(v) -> Literal:
    return Literal(v.isoformat() if hasattr(v, "isoformat") else str(v), datatype=XSD.dateTime)


def projection(eng: Store, as_of: str | None = None) -> Graph:
    """Derived RDF view of the live store.

    Direct triples use Owler's own terms (`o:`), so existing queries keep working. Two standard layers are added:
    - `same_as` in schema.yaml adds the mapped class or property (dcterms:, prov:, schema:) next to the own term;
    - every live assertion is a prov:Entity (reified with rdf:subject/predicate/object) that prov:wasDerivedFrom
      its evidence; the evidence prov:wasQuotedFrom its source and carries the quote as prov:value.
    """
    g = Graph()
    for prefix, ns in SPARQL_NS.items():
        g.bind(prefix, ns)
    sc = eng.schema
    for e in eng.conn.execute("SELECT * FROM entity WHERE namespace=?", (eng.cfg.namespace,)):
        s = ent_iri(e["id"])
        g.add((s, RDF.type, O[e["class"]]))
        cdef = sc.classes.get(e["class"])
        for v in (cdef.same_as if cdef else []):
            g.add((s, RDF.type, vocab_iri(v)))
        g.add((s, RDFS.label, Literal(e["label"])))
        if e["canonical_key"]:
            g.add((s, O["key"], Literal(e["canonical_key"])))
            g.add((s, DCT.identifier, Literal(e["canonical_key"])))
    live = {}
    for a in eng.conn.execute(f"SELECT a.* FROM assertion a WHERE a.namespace=$ns AND {LIVE}",
                              {"t": as_of, "ns": eng.cfg.namespace}):
        subj = ent_iri(a["subject"])
        o = ent_iri(a["object"]) if a["object_is_entity"] else Literal(a["object"])
        g.add((subj, O[a["predicate"]], o))
        pdef = sc.predicates.get(a["predicate"])
        for v in (pdef.same_as_list() if pdef else []):
            g.add((subj, vocab_iri(v), o))
        node = URIRef("urn:owler:a:" + a["id"])
        live[a["id"]] = node
        g.add((node, RDF.type, PROV.Entity))
        g.add((node, RDF.type, RDF.Statement))
        g.add((node, RDF.subject, subj))
        g.add((node, RDF.predicate, O[a["predicate"]]))
        g.add((node, RDF.object, o))
        g.add((node, PROV.generatedAtTime, _ts(a["recorded_at"])))
        if a["valid_from"]:
            g.add((node, O["validFrom"], Literal(a["valid_from"])))
        if a["run_id"]:
            run = URIRef("urn:owler:run:" + a["run_id"])
            g.add((run, RDF.type, PROV.Activity))
            g.add((node, PROV.wasGeneratedBy, run))
        g.add((node, O["origin"], Literal(a["origin"])))
        if a["s1_rank"] is not None:
            g.add((node, O["rank"], Literal(float(a["s1_rank"]))))
    if live:
        sources = set()
        for v in eng.conn.execute("SELECT id, assertion_id, source_id, quote FROM evidence WHERE assertion_id IN "
                                  "(SELECT unnest($ids::VARCHAR[]))", {"ids": list(live)}):
            ev, src = URIRef("urn:owler:v:" + v["id"]), URIRef("urn:owler:s:" + v["source_id"])
            g.add((ev, RDF.type, PROV.Entity))
            g.add((ev, PROV.value, Literal(v["quote"])))
            g.add((ev, PROV.wasQuotedFrom, src))
            g.add((live[v["assertion_id"]], PROV.wasDerivedFrom, ev))
            sources.add(v["source_id"])
        for srow in eng.conn.execute("SELECT id, uri, kind, sha256, ingested_at FROM source WHERE id IN "
                                     "(SELECT unnest($ids::VARCHAR[]))", {"ids": list(sources)}):
            src = URIRef("urn:owler:s:" + srow["id"])
            g.add((src, RDF.type, PROV.Entity))
            g.add((src, DCT.source, Literal(srow["uri"])))
            g.add((src, O["sourceKind"], Literal(srow["kind"])))
            g.add((src, O["sha256"], Literal(srow["sha256"])))
            g.add((src, O["ingestedAt"], _ts(srow["ingested_at"])))
    return g


GRAPH_CHECK_FILE = "graph-check.json"


def graph_fingerprint(eng: Store) -> str:
    """What a full-graph check depends on beyond ingest (decision 59): the schema as loaded (with what it extends),
    shapes_extra.ttl, and every accepted review decision (merges, corrections, relabels, accepted quarantines; a
    merge also retracts duplicates). Ingest is checked at write time by the delta gate, so it is not included."""
    import hashlib

    extra = eng.cfg.domain / "shapes_extra.ttl"
    row = eng.conn.execute("SELECT count(*) AS n, max(decided_at) AS last FROM proposal WHERE status='accepted' "
                           "AND namespace=?", (eng.cfg.namespace,)).fetchone()
    parts = [eng.schema.model_dump_json(), extra.read_text() if extra.exists() else "", str(row["n"]), str(row["last"])]
    return hashlib.sha256("\x1f".join(parts).encode()).hexdigest()[:16]


def graph_check_state(eng: Store) -> dict:
    """The last full-graph check of this store and whether something it depends on changed since."""
    f = eng.cfg.home / GRAPH_CHECK_FILE
    if not f.exists():
        return {"checked": False, "stale": True}
    last = json.loads(f.read_text())
    return {"checked": True, "stale": last.get("fingerprint") != graph_fingerprint(eng),
            **{k: last.get(k) for k in ("at", "conforms", "violations", "by_kind")}}


NAME_PREDICATES = ("name", "title", "label", "alsoKnownAs")


def one_representation(eng: Store, max_len: int = 80) -> list[dict]:
    """Literals that name a known entity, other than the subject itself (decision 91): "owner: Data team" while
    Team:data exists should be a link, or one fact is a string and the other an entity and they never join.
    Short string literals only; name-like predicates (name, title, label, alsoKnownAs) and definitions are skipped."""
    from .align import norm_alias
    skip = set(NAME_PREDICATES) | {p for p, d in eng.schema.predicates.items() if d.shape == "definition"}
    preds = [p for p, d in eng.schema.predicates.items()
             if p not in skip and "string" in d.ranges() and not d.enum]
    if not preds:
        return []
    names: dict[str, set[str]] = {}
    for r in eng.conn.execute("SELECT a.entity_id, a.norm FROM alias a JOIN entity e ON e.id=a.entity_id "
                              "WHERE e.namespace=?", (eng.cfg.namespace,)).fetchall():
        names.setdefault(r["norm"], set()).add(r["entity_id"])
    out = []
    ph = ",".join("?" * len(preds))
    for a in eng.conn.execute(
            f"SELECT a.id, a.subject, a.predicate, a.object, e.class, e.canonical_key, e.label FROM assertion a "
            f"JOIN entity e ON e.id=a.subject WHERE a.namespace=? AND NOT a.object_is_entity AND a.status='accepted' "
            f"AND a.retracted_at IS NULL AND a.predicate IN ({ph}) AND length(a.object) <= ?",
            (eng.cfg.namespace, *preds, max_len)).fetchall():
        hits = names.get(norm_alias(a["object"]), set()) - {a["subject"]}
        for eid in sorted(hits):
            o = eng.conn.execute("SELECT class, canonical_key, label FROM entity WHERE id=?", (eid,)).fetchone()
            out.append({"kind": "literal_names_entity", "constraint": "OneRepresentation",
                        "entity": {"id": a["subject"], "class": a["class"], "key": a["canonical_key"],
                                   "label": a["label"]},
                        "predicate": a["predicate"], "assertion_id": a["id"],
                        "names": {"id": eid, "class": o["class"], "key": o["canonical_key"], "label": o["label"]},
                        "message": f"{a['predicate']} {a['object']!r} is a string, but {o['class']} {o['label']!r} "
                                   "exists: make it a link"})
    return out


def graph_check(eng: Store, limit: int = 200, if_needed: bool = False, save: bool = True) -> dict:
    """Full-graph SHACL pass: the gate shapes plus completeness (required predicates) over the whole live view.

    The ingest gate checks each candidate with its 1-hop neighbours only, so a few rules can still break later:
    an entity merge can join two values of a one-value predicate, a fact retracted on review can leave a required
    predicate empty, and a shape tightened in schema.yaml applies only to new writes. Run this after merges,
    reviews or schema edits, or on a schedule. It reads only; fixing is a review action. `save=False` (the
    dashboard) also leaves the saved result alone, so looking at a store changes nothing next to it.
    """
    from datetime import UTC, datetime

    from pyshacl import validate
    from rdflib.namespace import SH

    from .schema import schema_graph, to_shacl

    state = graph_check_state(eng)
    if if_needed and not state["stale"]:
        return {"skipped": True, "reason": "nothing changed since the last check", **state}
    fingerprint = graph_fingerprint(eng)

    g = projection(eng) + schema_graph(eng.schema)
    shapes = to_shacl(eng.schema) + to_shacl(eng.schema, completeness=True)
    extra = eng.cfg.domain / "shapes_extra.ttl"
    if extra.exists():
        shapes.parse(extra, format="turtle")
    conforms, rg, _ = validate(g, shacl_graph=shapes, inference="none")
    ent = {}
    for e in eng.conn.execute("SELECT id, class, canonical_key, label FROM entity WHERE namespace=?", (eng.cfg.namespace,)):
        ent[str(ent_iri(e["id"]))] = {"id": e["id"], "class": e["class"], "key": e["canonical_key"], "label": e["label"]}
    out, seen = [], set()
    for r in rg.subjects(RDF.type, SH.ValidationResult):
        focus, path = str(rg.value(r, SH.focusNode)), rg.value(r, SH.resultPath)
        comp = str(rg.value(r, SH.sourceConstraintComponent)).rsplit("#", 1)[-1].replace("ConstraintComponent", "")
        inv = rg.value(path, SH.inversePath) if path is not None else None
        pred = str(inv if inv is not None else path).replace(str(O), "") if path is not None else None
        if inv is not None and comp == "MaxCount":
            comp = "InverseMaxCount"     # one subject per object (cardinality.subjects: one, decision 83)
        key = (focus, pred, comp)
        if key in seen:
            continue
        seen.add(key)
        kind = {"MaxCount": "conflict", "InverseMaxCount": "conflict",
                "MinCount": "missing_required"}.get(comp, "shape")
        out.append({"kind": kind, "constraint": comp, "entity": ent.get(focus, {"iri": focus}), "predicate": pred,
                    "message": str(rg.value(r, SH.resultMessage) or "")})
    out += one_representation(eng)
    gl_classes = [c for c, d in eng.schema.classes.items() if d.glossary]
    gl_kinds = [k for k, d in eng.schema.sources.items() if d.glossary]
    if gl_classes:                      # entities their domain wants in a glossary and that have no entry (decision 90)
        cph, kph = ",".join("?" * len(gl_classes)), ",".join("?" * len(gl_kinds)) or "NULL"
        for e in eng.conn.execute(
                f"SELECT e.id, e.class, e.canonical_key, e.label FROM entity e WHERE e.namespace=? AND e.class IN ({cph}) "
                f"AND NOT EXISTS (SELECT 1 FROM assertion a JOIN evidence v ON v.assertion_id=a.id JOIN source s "
                f"ON s.id=v.source_id WHERE a.subject=e.id AND a.status='accepted' AND a.retracted_at IS NULL "
                f"AND s.kind IN ({kph})) ORDER BY e.label", (eng.cfg.namespace, *gl_classes, *gl_kinds)).fetchall():
            out.append({"kind": "no_glossary_entry", "constraint": "Glossary",
                        "entity": {"id": e["id"], "class": e["class"], "key": e["canonical_key"], "label": e["label"]},
                        "predicate": None, "message": f"{e['class']} {e['label']!r} has no entry in a glossary source"})
    out.sort(key=lambda v: (v["kind"], v["predicate"] or "", str(v["entity"].get("key") or v["entity"].get("label"))))
    by_kind = {}
    for v in out:
        by_kind[v["kind"]] = by_kind.get(v["kind"], 0) + 1
    res = {"conforms": bool(conforms) and not out, "violations": len(out), "by_kind": by_kind}
    if save:
        (eng.cfg.home / GRAPH_CHECK_FILE).write_text(json.dumps(
            {"fingerprint": fingerprint, "at": datetime.now(UTC).isoformat(timespec="seconds"), **res}))
    return {**res, "results": out[:limit]}


def sparql(eng: Store, query: str, as_of: str | None = None, limit: int = 200) -> dict:
    from rdflib.plugins.sparql import prepareQuery
    from rdflib.plugins.sparql.algebra import traverse

    parsed = prepareQuery(query, initNs=SPARQL_NS)
    found = []
    traverse(parsed.algebra, visitPost=lambda n: found.append(n) if getattr(n, "name", "") == "ServiceGraphPattern" else None)
    if found:
        raise ValueError("SPARQL SERVICE (federated queries) is not allowed")
    g = projection(eng, as_of)
    res = g.query(parsed, initNs=SPARQL_NS)
    vars_ = [str(v) for v in res.vars] if res.vars else []
    rows = []
    for r in res:
        rows.append({v: (str(r[v]) if r[v] is not None else None) for v in vars_})
        if len(rows) >= limit:
            break
    return {"vars": vars_, "rows": rows}


def run_cqs(eng: Store, path: Path | None = None) -> dict:
    path = path or eng.cfg.domain / "cqs.yaml"
    if not path.exists():
        return {"error": f"no cqs file at {path}", "total": 0, "passed": 0, "coverage": 0.0, "results": []}
    cqs = yaml.safe_load(path.read_text())
    results = []
    for cq in cqs:
        try:
            got = sparql(eng, cq["sparql"], limit=10_000)["rows"]
            # `ordered: true`: the rows must come back in the expected order (ORDER BY in the query), e.g. the
            # steps of a process (decision 84); otherwise rows are compared as a set
            order = (lambda rows: list(rows)) if cq.get("ordered") else sorted
            got_set = order(tuple(r.values()) for r in got)
            want = order(tuple(r) for r in cq.get("expect", []))
            ok = got_set == want if "expect" in cq else len(got_set) >= cq.get("min_rows", 1)
            diff = {} if ok else {"got": got_set[:10], "want": want[:10]}
            if not ok and "expect" in cq:   # the full difference: got/want are cut at 10 rows
                diff |= {"missing": sorted(set(want) - set(got_set)), "extra": sorted(set(got_set) - set(want))}
            results.append({"id": cq["id"], "question": cq["question"], "passed": ok, **diff})
        except Exception as e:  # noqa: BLE001 - a broken query is a failed CQ, not a crash
            results.append({"id": cq["id"], "question": cq["question"], "passed": False, "error": str(e)})
    passed = sum(r["passed"] for r in results)
    return {"total": len(results), "passed": passed, "coverage": round(passed / len(results), 3) if results else 0.0,
            "results": results}


def export_nquads(eng: Store, out: Path) -> int:
    ds = Dataset()
    n = 0
    for a in eng.conn.execute("SELECT * FROM assertion WHERE status='accepted' AND retracted_at IS NULL"):
        g = ds.graph(URIRef(f"urn:owler:a:{a['id']}"))
        o = ent_iri(a["object"]) if a["object_is_entity"] else Literal(a["object"])
        g.add((ent_iri(a["subject"]), O[a["predicate"]], o))
        n += 1
    out.write_text(ds.serialize(format="nquads"))
    return n


def proposals(eng: Store, status: str = "pending", kind: str | None = None, limit: int = 100) -> list[dict]:
    q = "SELECT * FROM proposal WHERE status=?" + (" AND kind=?" if kind else "") + " ORDER BY id LIMIT ?"
    args = (status, kind, limit) if kind else (status, limit)
    return [{"id": r["id"], "kind": r["kind"], "status": r["status"], **json.loads(r["payload"])}
            for r in eng.conn.execute(q, args)]
