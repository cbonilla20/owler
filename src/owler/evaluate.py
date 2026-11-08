"""Evaluation against a gold file: precision/recall, categorizer separation, provenance, CQs, SHACL."""

from __future__ import annotations

import re
from pathlib import Path

import yaml
from pyshacl import validate
from rdflib.namespace import RDF, SH

from . import query
from .engine import Engine
from .schema import O, to_shacl


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", str(s).strip().lower())


def _ref_str(eng: Engine, cls: str, key: str | None, label: str | None) -> str:
    k = key or (eng.schema.extract_key(cls, label or "") if cls in eng.schema.classes else None)
    return f"{cls}:{_norm(k or label or '')}"


def _gold_str(eng: Engine, spec) -> str:
    spec = str(spec)
    m = re.match(r"^([A-Z][A-Za-z]+):(.+)$", spec)
    if m and m.group(1) in eng.schema.classes:
        cls, ref = m.groups()
        return _ref_str(eng, cls, eng.schema.normalize_key(cls, ref), ref)
    return "lit:" + _norm(spec)


def _fact_str(eng: Engine, s: str, p: str, o: str) -> str:
    return f"{s}|{p}|{o}"


def _auc(pos: list[float], neg: list[float]) -> float | None:
    if not pos or not neg:
        return None
    wins = sum((a > b) + 0.5 * (a == b) for a in pos for b in neg)
    return round(wins / (len(pos) * len(neg)), 3)


def evaluate(eng: Engine, gold_path: Path) -> dict:
    gold = yaml.safe_load(Path(gold_path).read_text())
    g_s0 = {_fact_str(eng, _gold_str(eng, s), p, _gold_str(eng, o)) for s, p, o in gold.get("s0", [])}
    g_s1 = {_fact_str(eng, _gold_str(eng, s), p, _gold_str(eng, o)) for s, p, o in gold.get("s1", [])}

    acc: dict[str, dict] = {}
    for a in eng.conn.execute(
        "SELECT a.*, s.class sc, s.canonical_key sk, s.label sl, o.class oc, o.canonical_key ok, o.label ol "
        "FROM assertion a JOIN entity s ON s.id=a.subject LEFT JOIN entity o ON o.id=a.object AND a.object_is_entity "
        "WHERE a.status='accepted' AND a.retracted_at IS NULL"):
        so = _ref_str(eng, a["sc"], a["sk"], a["sl"])
        ob = _ref_str(eng, a["oc"], a["ok"], a["ol"]) if a["object_is_entity"] else "lit:" + _norm(a["object"])
        acc[_fact_str(eng, so, a["predicate"], ob)] = {"origin": a["origin"], "kind": a["kind"], "rank": a["s1_rank"],
                                                        "pred": a["predicate"]}
    s1_preds = {p for p, d in eng.schema.predicates.items() if d.s1}
    s0_hit = len(g_s0 & set(acc))
    s1_acc = {f for f, v in acc.items() if v["origin"] == "s1" and v["kind"] == "fact" and v["pred"] in s1_preds}
    s1_tp = len(s1_acc & g_s1)
    precision = round(s1_tp / len(s1_acc), 3) if s1_acc else None
    recall = round(len(g_s1 & set(acc)) / len(g_s1), 3) if g_s1 else None

    # categorizer separation: every S1 fact candidate that had a rank, labelled by gold membership
    pos, neg = [], []
    for f, v in acc.items():
        if v["origin"] == "s1" and v["kind"] == "fact" and v["rank"] is not None and v["pred"] in s1_preds:
            (pos if f in g_s1 else neg).append(v["rank"])
    for p in query.proposals(eng, limit=10_000):
        if p["kind"] == "quarantine" and p.get("origin") == "s1" and p.get("s1_rank") is not None \
                and p["predicate"] in s1_preds:
            sub, ob = p["subject"], p["object"]
            so = _ref_str(eng, sub["cls"], sub.get("key"), sub.get("label"))
            obs = _ref_str(eng, ob["cls"], ob.get("key"), ob.get("label")) if isinstance(ob, dict) else "lit:" + _norm(ob)
            (pos if _fact_str(eng, so, p["predicate"], obs) in g_s1 else neg).append(p["s1_rank"])

    # triage
    tri_total = len(gold.get("triage", {}))
    tri_ok = tri_set = 0
    for key, want in gold.get("triage", {}).items():
        e = query.find_entity(eng, key, "Issue")
        if not e:
            continue
        r = eng.conn.execute("SELECT object FROM assertion WHERE subject=? AND predicate='issueType' AND status='accepted'",
                             (e["id"],)).fetchone()
        if r:
            tri_set += 1
            tri_ok += r["object"] == want

    # completeness (required predicates) via SHACL on the projection
    g = query.projection(eng)
    _, rg, _ = validate(g, shacl_graph=to_shacl(eng.schema, completeness=True), inference="none")
    violating = {str(n) for n in rg.objects(None, SH.focusNode)}
    target = {s for c, d in eng.schema.classes.items() if d.required for s in g.subjects(RDF.type, O[c])}
    complete = round(1 - len({str(s) for s in target} & violating) / len(target), 3) if target else 1.0

    cq = query.run_cqs(eng)
    ver = query.verify(eng)
    res = {
        "s0_recall": round(s0_hit / len(g_s0), 3) if g_s0 else None,
        "s1_precision": precision, "s1_recall": recall, "s1_accepted": len(s1_acc),
        "categorizer_auc": _auc(pos, neg), "categorizer_pos_neg": [len(pos), len(neg)],
        "triage_accuracy": round(tri_ok / tri_set, 3) if tri_set else None,   # of the issues it answered; abstentions go to review
        "triage_coverage": round(tri_set / tri_total, 3) if tri_total else None,
        "provenance_completeness": ver["provenance_completeness"],
        "required_fields_complete": complete,
        "cq_coverage": cq["coverage"], "cq_failed": [r["id"] for r in cq["results"] if not r["passed"]],
        "quarantined": eng.conn.execute("SELECT count(*) FROM proposal WHERE kind='quarantine'").fetchone()[0],
        "non_factual_routed": eng.conn.execute(
            "SELECT count(*) FROM proposal WHERE kind='quarantine' AND payload LIKE '%non_factual:%'").fetchone()[0],
    }
    failed = []
    for k, floor in gold.get("thresholds", {}).items():
        v = res.get(k)
        if v is None or v < floor:
            failed.append({"metric": k, "value": v, "required": floor})
    res["threshold_failures"] = failed
    res["passed"] = not failed
    return res
