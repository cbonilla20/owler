"""One name, one thing: merge entities that extraction filed under different classes (decision 103).

S1 picks a class per chunk, so one name can end up as two or three entities ("Campaign" as a business object in
one section and as a component in another). This pass groups entities by their normalised name and, in each group
with more than one class, merges the smaller ones into the best supported one when that is safe:

- only entities whose live facts all come from S1 take part. An entity with a deterministic, authored or reviewed
  fact (a table column, a parsed step) has the class its source gave it and is never merged or merged into;
- the target is the entity with the most live facts; a tie between classes is left alone (no evidence for either);
- an entity is merged only if every one of its facts is still valid with the target's class (the predicate's domain
  or range accepts it). Otherwise it stays, and the report says which predicate blocks it;
- named entities (with a canonical key, such as `#12` or `@alice`) are left alone: their key already decides.

Each merge is recorded as a `merge` proposal with reason `cross_class` and accepted by `consolidate`, so it is
audited like a reviewed merge (aliases kept, duplicate facts retracted, one-value conflicts refuse the merge).
Without `apply` nothing is written.
"""

from __future__ import annotations

from collections import defaultdict

from .align import norm_alias
from .query import LIVE


def _entities(eng) -> list[dict]:
    ns = eng.cfg.namespace
    rows = eng.conn.execute(
        f"""WITH f AS (SELECT a.id, a.subject e, a.predicate, 's' side, a.origin FROM assertion a
                       WHERE a.namespace=$ns AND {LIVE}
                       UNION ALL
                       SELECT a.id, a.object e, a.predicate, 'o' side, a.origin FROM assertion a
                       WHERE a.namespace=$ns AND a.object_is_entity AND {LIVE})
            SELECT e.id, e.class, e.label, e.canonical_key, count(f.id) n,
                   count(f.id) FILTER (WHERE f.origin <> 's1') fixed,
                   list(DISTINCT f.predicate || ':' || f.side) uses
            FROM entity e JOIN f ON f.e=e.id WHERE e.namespace=$ns
            GROUP BY e.id, e.class, e.label, e.canonical_key""", {"ns": ns, "t": None}).fetchall()
    return [dict(r) for r in rows]


def _blocker(schema, e: dict, cls: str) -> str | None:
    """The first fact of `e` that `cls` could not hold (domain for subjects, range for objects), else None."""
    anc = set(schema.ancestors(cls))
    for u in sorted(e["uses"]):
        pred, side = u.rsplit(":", 1)
        d = schema.predicates.get(pred)
        if d is None:
            return pred
        allowed = d.domains() if side == "s" else d.ranges()
        if not anc & set(allowed):
            return pred
    return None


def plan(eng) -> dict:
    groups: dict[str, list[dict]] = defaultdict(list)
    for e in _entities(eng):
        if not e["canonical_key"] or e["canonical_key"] == e["label"]:
            groups[norm_alias(e["label"])].append(e)
    merges, kept = [], []
    for name, ents in sorted(groups.items()):
        if len({e["class"] for e in ents}) < 2:
            continue
        movable = [e for e in ents if not e["fixed"]]
        fixed = [e for e in ents if e["fixed"]]
        if len({e["class"] for e in movable}) < 2:
            kept.append({"name": name, "classes": sorted({e["class"] for e in ents}),
                         "why": "set by deterministic or reviewed facts" if fixed else "one class"})
            continue
        movable.sort(key=lambda e: -e["n"])
        top = movable[0]
        if any(e["n"] == top["n"] and e["class"] != top["class"] for e in movable[1:]):
            kept.append({"name": name, "classes": sorted({e["class"] for e in movable}),
                         "why": f"tie at {top['n']} facts"})
            continue
        for e in movable[1:]:
            if e["class"] == top["class"]:
                continue
            b = _blocker(eng.schema, e, top["class"])
            if b:
                kept.append({"name": name, "classes": [e["class"], top["class"]],
                             "why": f"{e['class']} {e['label']!r} has a {b} fact a {top['class']} cannot hold"})
                continue
            merges.append({"new": e["id"], "near": top["id"], "label": e["label"], "from_class": e["class"],
                           "to_class": top["class"], "facts_moved": e["n"], "target_facts": top["n"]})
    return {"groups": sum(len({e["class"] for e in v}) > 1 for v in groups.values()),
            "merges": merges, "kept": kept}


def run(eng, apply: bool = False, actor: str = "consolidate") -> dict:
    from . import review
    p = plan(eng)
    done, refused = [], []
    if apply:
        for m in p["merges"]:
            pid = eng.propose("merge", {"new": m["new"], "near": m["near"], "similarity": 1.0,
                                        "reason": "cross_class", "from_class": m["from_class"],
                                        "to_class": m["to_class"]}, None)
            try:
                review.accept(eng, pid, actor, "same name under two classes (decision 103)")
                done.append({**m, "proposal": pid})
            except review.ReviewError as ex:
                review.reject(eng, pid, actor, f"refused: {ex}")
                refused.append({**m, "proposal": pid, "why": str(ex)})
        if done:
            eng.wrote()
    return {"applied": apply, "groups": p["groups"], "merges_planned": len(p["merges"]), "merged": len(done),
            "refused": refused, "kept": len(p["kept"]), "merges": done if apply else p["merges"],
            "kept_list": p["kept"]}
