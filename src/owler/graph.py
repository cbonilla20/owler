"""Graph walks over the accepted facts (decision 85): the shortest typed path between two entities and a filtered
neighbourhood. Entity-to-entity facts only (literals are not nodes); both directions are walked, and a fact walked
against its direction is reported with the predicate's inverse name when the schema gives one (decision 83).
Read-only; every edge carries its assertion id and one verified-at-ingest quote, so an answer can be cited.
"""

from __future__ import annotations

from .query import LIVE, find_entity
from .store import Store

MAX_DEPTH = 6
MAX_NODES = 500          # a neighbourhood stops growing here and says so


def _node(eng: Store, eid: str) -> dict:
    r = eng.conn.execute("SELECT id, class, canonical_key, label FROM entity WHERE id=?", (eid,)).fetchone()
    return {"id": r["id"], "class": r["class"], "key": r["canonical_key"], "label": r["label"]} if r else {"id": eid}


def _quote(eng: Store, aid: str) -> dict | None:
    r = eng.conn.execute("SELECT v.quote, s.uri FROM evidence v JOIN source s ON s.id=v.source_id "
                         "WHERE v.assertion_id=? ORDER BY v.id LIMIT 1", (aid,)).fetchone()
    return {"quote": r["quote"], "source": r["uri"]} if r else None


def _edges(eng: Store, ids: list[str], predicates: list[str] | None, as_of: str | None) -> list[dict]:
    """Live entity-to-entity facts touching any of `ids`, as (assertion, subject, predicate, object)."""
    if not ids:
        return []
    ph = ",".join(f"$i{n}" for n in range(len(ids)))
    params = {"t": as_of, **{f"i{n}": v for n, v in enumerate(ids)}}
    pf = ""
    if predicates:
        pf = " AND a.predicate IN (" + ",".join(f"$p{n}" for n in range(len(predicates))) + ")"
        params |= {f"p{n}": v for n, v in enumerate(predicates)}
    return [dict(r) for r in eng.conn.execute(
        f"SELECT a.id, a.subject, a.predicate, a.object FROM assertion a WHERE a.object_is_entity "
        f"AND (a.subject IN ({ph}) OR a.object IN ({ph})){pf} AND {LIVE} ORDER BY a.id", params).fetchall()]


def _step(eng: Store, e: dict, here: str) -> dict:
    forward = e["subject"] == here
    pdef = eng.schema.predicates.get(e["predicate"])
    out = {"from": here, "to": e["object"] if forward else e["subject"], "predicate": e["predicate"],
           "direction": "forward" if forward else "backward", "assertion_id": e["id"]}
    if not forward and pdef and pdef.inverse:
        out["reads_as"] = pdef.inverse
    return out


def _resolve(eng: Store, ref: str, cls: str | None) -> dict | None:
    return find_entity(eng, ref, cls)


def path(eng: Store, src: str, dst: str, max_depth: int = 4, predicates: list[str] | None = None,
         src_cls: str | None = None, dst_cls: str | None = None, as_of: str | None = None) -> dict:
    """Shortest chain of facts from `src` to `dst` (breadth-first, both directions), or found: false."""
    a, b = _resolve(eng, src, src_cls), _resolve(eng, dst, dst_cls)
    if not a or not b:
        return {"error": f"entity not found: {src if not a else dst}"}
    max_depth = max(1, min(max_depth, MAX_DEPTH))
    if a["id"] == b["id"]:
        return {"found": True, "length": 0, "from": _node(eng, a["id"]), "to": _node(eng, b["id"]), "steps": []}
    prev: dict[str, dict] = {a["id"]: {}}
    frontier = [a["id"]]
    for _ in range(max_depth):
        nxt = []
        for e in _edges(eng, frontier, predicates, as_of):
            for here in {e["subject"], e["object"]} & set(frontier):
                st = _step(eng, e, here)
                if st["to"] not in prev:
                    prev[st["to"]] = st
                    nxt.append(st["to"])
        if b["id"] in prev:
            chain, cur = [], b["id"]
            while cur != a["id"]:
                st = prev[cur]
                chain.append(st)
                cur = st["from"]
            chain.reverse()
            steps = [{**s, "from": _node(eng, s["from"]), "to": _node(eng, s["to"]),
                      "evidence": _quote(eng, s["assertion_id"])} for s in chain]
            return {"found": True, "length": len(steps), "from": _node(eng, a["id"]), "to": _node(eng, b["id"]),
                    "steps": steps}
        frontier = sorted(set(nxt))
        if not frontier:
            break
    return {"found": False, "from": _node(eng, a["id"]), "to": _node(eng, b["id"]), "max_depth": max_depth,
            "predicates": predicates}


def neighbourhood(eng: Store, ref: str, cls: str | None = None, depth: int = 1, predicates: list[str] | None = None,
                  classes: list[str] | None = None, as_of: str | None = None) -> dict:
    """Entities within `depth` facts of `ref`, walking only `predicates` (all when None) and keeping only nodes of
    `classes` (with subclasses; the start is always kept). A node of another class is not walked through."""
    e = _resolve(eng, ref, cls)
    if not e:
        return {"error": f"entity not found: {ref}"}
    depth = max(1, min(depth, MAX_DEPTH))
    keep = None
    if classes:
        keep = {c for c in eng.schema.classes if any(x in classes for x in eng.schema.ancestors(c))} | set(classes)
    dist, edges, frontier, truncated = {e["id"]: 0}, {}, [e["id"]], False
    for d in range(1, depth + 1):
        nxt = []
        for ed in _edges(eng, frontier, predicates, as_of):
            for here in {ed["subject"], ed["object"]} & set(frontier):
                st = _step(eng, ed, here)
                other = st["to"]
                if keep is not None and other not in dist and _node(eng, other).get("class") not in keep:
                    continue
                if ed["id"] not in edges:
                    edges[ed["id"]] = {"assertion_id": ed["id"], "subject": ed["subject"], "predicate": ed["predicate"],
                                       "object": ed["object"]}
                if other not in dist:
                    if len(dist) >= MAX_NODES:
                        truncated = True
                        continue
                    dist[other] = d
                    nxt.append(other)
        frontier = sorted(set(nxt))
        if not frontier:
            break
    inv = {p: d.inverse for p, d in eng.schema.predicates.items() if d.inverse}
    out_edges = []
    for ed in edges.values():
        if ed["subject"] in dist and ed["object"] in dist:
            out_edges.append({**ed, **({"inverse": inv[ed["predicate"]]} if ed["predicate"] in inv else {}),
                              "evidence": _quote(eng, ed["assertion_id"])})
    nodes = [{**_node(eng, n), "distance": k} for n, k in sorted(dist.items(), key=lambda kv: (kv[1], kv[0]))]
    return {"entity": _node(eng, e["id"]), "depth": depth, "predicates": predicates, "classes": classes,
            "as_of": as_of, "nodes": nodes, "edges": out_edges, "truncated": truncated}
