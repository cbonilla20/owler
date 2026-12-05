"""One name, one thing: merge entities that name the same thing (decisions 103, 106, 109).

Extraction resolves names chunk by chunk, so one thing can end up as several entities. `consolidate` cleans that up
in three stages, deterministic first; the categorizer only answers what the name rules leave open:

1. `spelling` (same class) - entities whose names are one spelling once case, separators, camelCase, plurals,
   accents and word order are ignored (`sameness.key`: `arq Worker` / `arq Workers`, `ContentBlock` /
   `Content Blocks`). Resolution matched names by `norm_alias` only and never embeds code-shaped names, so these
   stay apart. They merge into the entity with the most facts.
2. `cross_class` (decision 103) - the same name under two or more classes. Entities whose live facts all come from
   S1 merge into the best supported one when every fact fits its class; a tie between classes is left alone.
   *Refinement* (decision 106): an entity with deterministic facts keeps its class against S1, except that it may
   move into a *subclass* entity of the same name when every one of its facts still fits there. A parser gives a
   diagram node the generic class (`Component`); S1 saying `Module` or `LLMModel` refines it and contradicts
   nothing. Code-shaped names (`order_tracking`, `scheduler.py`) never refine: the code for a thing is not the thing.
3. `triage` - pending `merge` proposals from embedding resolution (similarity between `merge_propose` and
   `merge_auto`). `sameness.judge` accepts or rejects each from the two names; the rest go to the categorizer with
   each entity's quotes, which accepts at P(same) >= `merge_same_min` and rejects at <= `merge_different_max`.
   Anything between stays pending for a person.
4. `agent` (decision 109, opt-in per class with `merge: {agent: true}`) - names no rule can join (`Lucia Vega` /
   `lucia-vega-acme`): the profile's agent engine groups them from each name's profile in the store; `high`
   groups merge, `medium` ones stay pending (see `identity.py`). Skipped without an agent engine.

Only entities without a canonical key take part (a key already decides). Every merge or rejection is a proposal
decided by `consolidate` with the rule (or the categorizer's P) in its note, so it is audited like a reviewed one;
accepting goes through `review.accept` (aliases kept, duplicates retracted, one-value conflicts refuse the merge).
Without `apply` nothing is written and the categorizer is not asked.
"""

from __future__ import annotations

import json
from collections import defaultdict

from . import sameness
from .categorizer import yes_prob
from .query import LIVE
from .thresholds import effective

ACTOR = "consolidate"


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
    return [dict(r) for r in rows if not r["canonical_key"] or r["canonical_key"] == r["label"]]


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


def _merge(new: dict, near: dict, rule: str) -> dict:
    return {"new": new["id"], "near": near["id"], "label": new["label"], "into": near["label"],
            "from_class": new["class"], "to_class": near["class"], "rule": rule,
            "facts_moved": new["n"], "target_facts": near["n"]}


def _spelling(ents: list[dict]) -> list[dict]:
    groups: dict[tuple, list[dict]] = defaultdict(list)
    for e in ents:
        groups[(e["class"], sameness.key(e["label"]))].append(e)
    out = []
    for (_, k), g in sorted(groups.items()):
        if not k or len(g) < 2:
            continue
        g = sorted(g, key=lambda e: (-e["n"], e["label"]))
        while g:                                    # each entity joins the best supported one it is a spelling of
            top, rest = g[0], g[1:]
            same = [e for e in rest if sameness.one_spelling(e["label"], top["label"])]
            out += [_merge(e, top, "spelling") for e in same]
            g = [e for e in rest if e not in same]
    return out


def _cross_class(schema, ents: list[dict]) -> tuple[list[dict], list[dict]]:
    groups: dict[str, list[dict]] = defaultdict(list)
    for e in ents:
        groups[sameness.key(e["label"])].append(e)
    merges, kept = [], []
    for name, g in sorted(groups.items()):
        if not name or len({e["class"] for e in g}) < 2:
            continue
        fixed = [e for e in g if e["fixed"]]
        movable = [e for e in g if not e["fixed"]]
        for f in list(fixed):                                   # refinement into a subclass (decision 106)
            if sameness.is_code(f["label"]):
                continue
            subs = [t for t in g if t is not f and t["class"] != f["class"]
                    and f["class"] in schema.ancestors(t["class"])]
            if len({t["class"] for t in subs}) != 1:
                continue
            t = max(subs, key=lambda t: t["n"])
            b = _blocker(schema, f, t["class"])
            if b:
                kept.append({"name": name, "classes": [f["class"], t["class"]],
                             "why": f"{f['class']} {f['label']!r} has a {b} fact a {t['class']} cannot hold"})
                continue
            merges.append(_merge(f, t, "refine"))
            fixed.remove(f)
        if len({e["class"] for e in fixed + movable}) < 2:       # refinement settled the group
            continue
        if len({e["class"] for e in movable}) < 2:
            kept.append({"name": name, "classes": sorted({e["class"] for e in fixed + movable}),
                         "why": "set by deterministic or reviewed facts"})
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
            b = _blocker(schema, e, top["class"])
            if b:
                kept.append({"name": name, "classes": [e["class"], top["class"]],
                             "why": f"{e['class']} {e['label']!r} has a {b} fact a {top['class']} cannot hold"})
                continue
            merges.append(_merge(e, top, "cross_class"))
    return merges, kept


def _pending(eng) -> list[dict]:
    rows = eng.conn.execute(
        "SELECT p.id, p.payload FROM proposal p WHERE p.namespace=? AND p.kind='merge' AND p.status='pending' "
        "ORDER BY p.created_at, p.id", (eng.cfg.namespace,)).fetchall()
    out = []
    for r in rows:
        pl = json.loads(r["payload"])
        if pl.get("reason"):                                    # only embedding proposals; ours are decided at once
            continue
        a = eng.conn.execute("SELECT id, class, label FROM entity WHERE id=?", (pl["new"],)).fetchone()
        b = eng.conn.execute("SELECT id, class, label FROM entity WHERE id=?", (pl["near"],)).fetchone()
        if a and b:
            out.append({"proposal": r["id"], "new": dict(a), "near": dict(b), "similarity": pl.get("similarity")})
    return out


def _quotes(eng, eid: str, n: int = 3) -> list[str]:
    return [r["quote"] for r in eng.conn.execute(
        f"""SELECT DISTINCT ev.quote FROM assertion a JOIN evidence ev ON ev.assertion_id=a.id
            WHERE (a.subject=$e OR (a.object_is_entity AND a.object=$e)) AND {LIVE} ORDER BY ev.quote LIMIT {n}""",
        {"e": eid, "t": None}).fetchall()]


def plan(eng) -> dict:
    """What each stage would do, from the names and the store alone (no categorizer, nothing written)."""
    ents = _entities(eng)
    spelling = _spelling(ents)
    gone = {m["new"] for m in spelling}
    cross, kept = _cross_class(eng.schema, [e for e in ents if e["id"] not in gone])
    triage = []
    for p in _pending(eng):
        verdict, rule = sameness.judge(p["new"]["label"], p["near"]["label"], p["new"]["class"])
        triage.append({**p, "verdict": verdict, "rule": rule})
    return {"spelling": spelling, "cross_class": cross, "kept": kept, "triage": triage}


def run(eng, apply: bool = False, decide: bool = True, actor: str = ACTOR, agent: bool = True) -> dict:
    from . import identity, review
    p = plan(eng)
    summary = {"applied": apply,
               "spelling": len(p["spelling"]),
               "cross_class": sum(m["rule"] == "cross_class" for m in p["cross_class"]),
               "refine": sum(m["rule"] == "refine" for m in p["cross_class"]),
               "kept": len(p["kept"]),
               "triage": _tally(p["triage"])}
    ask_agent = agent and bool(identity.agent_classes(eng.schema))
    if ask_agent and not apply:
        summary["agent"] = identity.run(eng, _entities(eng), False)
    if not apply:
        return {**summary, "merges": p["spelling"] + p["cross_class"], "kept_list": p["kept"],
                "triage_list": [_brief(t) for t in p["triage"]]}

    merged, refused = [], []
    for m in p["spelling"] + p["cross_class"]:
        reason = "spelling" if m["rule"] == "spelling" else "cross_class"     # review checks the class change
        pid = eng.propose("merge", {"new": m["new"], "near": m["near"], "similarity": 1.0, "reason": reason,
                                    "rule": m["rule"], "from_class": m["from_class"], "to_class": m["to_class"]}, None)
        note = {"spelling": "same name, another spelling (decision 106)",
                "refine": "same name; a subclass refines the parser's generic class (decision 106)",
                "cross_class": "same name under two classes (decision 103)"}[m["rule"]]
        try:
            review.accept(eng, pid, actor, note)
            merged.append({**m, "proposal": pid})
        except review.ReviewError as ex:
            review.reject(eng, pid, actor, f"refused: {ex}")
            refused.append({**m, "proposal": pid, "why": str(ex)})

    same_min = effective(eng.cfg, eng.schema, "merge_same_min").value
    diff_max = effective(eng.cfg, eng.schema, "merge_different_max").value
    asker = eng.categorizer if (decide and eng.categorizer.available) else None
    decided = defaultdict(int)
    for t in p["triage"]:
        st = eng.conn.execute("SELECT status FROM proposal WHERE id=?", (t["proposal"],)).fetchone()
        if not st or st["status"] != "pending":                 # superseded by an earlier merge
            decided["superseded"] += 1
            continue
        a, b = t["new"], t["near"]
        if not eng.conn.execute("SELECT 1 FROM entity WHERE id=?", (a["id"],)).fetchone() or \
                not eng.conn.execute("SELECT 1 FROM entity WHERE id=?", (b["id"],)).fetchone():
            decided["superseded"] += 1
            continue
        verdict, why = t["verdict"], f"rule {t['rule']}"
        if verdict is None and asker is not None:
            state, q = sameness.question(a["label"], b["label"], a["class"], _quotes(eng, a["id"]), _quotes(eng, b["id"]))
            pr = yes_prob(asker.decide(state, q)["same"])
            verdict = "same" if pr >= same_min else "different" if pr <= diff_max else None
            why = f"categorizer P(same)={pr:.2f}"
            decided["asked"] += 1
        try:
            if verdict == "same":
                review.accept(eng, t["proposal"], actor, f"{why} (decision 106)")
                decided["accepted"] += 1
            elif verdict == "different":
                review.reject(eng, t["proposal"], actor, f"{why} (decision 106)")
                decided["rejected"] += 1
            else:
                decided["left_pending"] += 1
        except review.ReviewError as ex:
            decided["left_pending"] += 1
            refused.append({"proposal": t["proposal"], "label": a["label"], "into": b["label"], "why": str(ex)})
    if ask_agent:                                               # stage 4 (decision 109), on what is left
        ag = identity.run(eng, _entities(eng), True)
        merged += ag.pop("merges", [])
        refused += ag.get("refused", [])
        ag["refused"] = len(ag.get("refused", []))
        summary["agent"] = ag
    if merged or decided.get("accepted") or decided.get("rejected"):
        eng.wrote()
    if asker is None and any(t["verdict"] is None for t in p["triage"]):
        summary["categorizer"] = "not available: pairs the rules leave open stay pending"
    return {**summary, "merged": len(merged), "decided": dict(decided), "refused": refused,
            "merges": merged, "kept_list": p["kept"]}


def _tally(triage: list[dict]) -> dict:
    out: dict[str, int] = defaultdict(int)
    for t in triage:
        out[f"{t['verdict']}:{t['rule']}" if t["verdict"] else "ask_categorizer"] += 1
    return dict(sorted(out.items()))


def _brief(t: dict) -> dict:
    return {"proposal": t["proposal"], "label": t["new"]["label"], "near": t["near"]["label"],
            "class": t["new"]["class"], "similarity": t["similarity"], "verdict": t["verdict"], "rule": t["rule"]}
