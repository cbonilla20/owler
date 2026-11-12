"""Offline consistency checks for the software-gold50 domain. Never calls a model server.

    uv run python examples/software-gold50/check_gold.py              # static + offline engine checks
    uv run python examples/software-gold50/check_gold.py --home H     # also audit a store built live from this domain

Offline checks:
  1. every YAML file parses; gold s0/s1 items are 3-item lists whose classes/predicates exist in schema.yaml
  2. gold.yaml s1 == s1_evidence.yaml facts (same order); every quote is verbatim inside ONE chunk of its ADR
     (chunked with owler.sources.chunk_blob, exactly as ingestion does); every negatives.yaml quote is in its source
  3. S0-only engine run (hash embedder, S1 disabled, no categorizer): S0 recall on gold, and which S0 negatives the
     mappers emit (compared with the `mapper_emits` flag)
  4. oracle run: S1 replaced by the gold facts (+ the non-factual negatives with their true modality) and the
     categorizer by the gold triage. Shows the gold passes the gate and SHACL, negatives are routed to proposals,
     and every competency question is answerable: expected S1 P/R 1.0, CQ 25/25, triage 1.0.
     This validates the gold and the CQs, not any model. Nothing is written to s1_cache.jsonl.
Live audit (--home): lists negatives that were accepted as facts and gold S1 facts that are missing.
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import sys
import tempfile
from pathlib import Path

import yaml

from owler import query
from owler.config import Config
from owler.engine import Engine
from owler.evaluate import _fact_str, _gold_str, _norm, _ref_str, evaluate
from owler.models import Candidate, Ref
from owler.schema import load_schema
from owler.sources import chunk_blob

DOMAIN = Path(__file__).resolve().parent
DATA = DOMAIN / "data"
NO_SERVER = "http://127.0.0.1:9/v1"   # discard port: any accidental model call fails fast instead of reaching oMLX
SCHEMA = load_schema(DOMAIN / "schema.yaml")
problems: list[str] = []


def bad(msg: str) -> None:
    problems.append(msg)
    print("  FAIL", msg)


def load(name: str):
    return yaml.safe_load((DOMAIN / name).read_text())


def split_ref(spec: str) -> tuple[str | None, str]:
    """Same rule as evaluate._gold_str: "Class:ref" only when Class is a schema class, else a literal."""
    m = re.match(r"^([A-Z][A-Za-z]+):(.+)$", str(spec))
    return (m.group(1), m.group(2)) if m and m.group(1) in SCHEMA.classes else (None, str(spec))


# ---- 1. YAML and schema conformance -------------------------------------------------------------
def check_yaml(schema, gold, cqs, ev, neg) -> None:
    print("[1] YAML parses; gold items conform to schema.yaml")
    for stage in ("s0", "s1"):
        for item in gold[stage]:
            if not (isinstance(item, list) and len(item) == 3):
                bad(f"gold {stage} item is not a 3-item list: {item}")
                continue
            s, p, o = item
            sc, _ = split_ref(s)
            oc, _ = split_ref(o)
            pd = schema.predicates.get(p)
            if pd is None:
                bad(f"unknown predicate {p} in {item}")
                continue
            if sc not in pd.domains():
                bad(f"subject class {sc} not in domain of {p}: {item}")
            rng = pd.ranges()
            if oc is None and not schema.is_literal_range(p):
                bad(f"literal object for entity predicate {p}: {item}")
            if oc is not None and oc not in rng:
                bad(f"object class {oc} not in range of {p}: {item}")
            if pd.enum and oc is None and str(o) not in pd.enum:
                bad(f"{o!r} not in enum of {p}")
            if stage == "s1" and not pd.s1:
                bad(f"s1 gold uses non-S1 predicate {p}")
    ids = [c["id"] for c in cqs]
    if len(ids) != len(set(ids)):
        bad("duplicate CQ ids")
    print(f"  s0={len(gold['s0'])} s1={len(gold['s1'])} triage={len(gold['triage'])} cqs={len(cqs)} "
          f"evidence={len(ev)} negatives s1={len(neg['s1'])} s0={len(neg['s0'])}")


# ---- 2. quotes ----------------------------------------------------------------------------------
def adr_chunks(fname: str) -> list[str]:
    return [t for t, _ in chunk_blob("markdown", (DATA / "adr" / fname).read_text())]


def check_quotes(gold, ev, neg) -> None:
    print("[2] gold.yaml s1 == s1_evidence.yaml; quotes verbatim in exactly one chunk")
    if [list(e["fact"]) for e in ev] != [list(x) for x in gold["s1"]]:
        bad("gold.yaml s1 and s1_evidence.yaml facts differ (content or order)")
    if len({tuple(x) for x in gold["s1"]}) != len(gold["s1"]):
        bad("duplicate S1 gold facts")
    n = 0
    for e in ev:
        hits = [c for c in adr_chunks(e["source"]) if e["quote"] in c]
        if len(hits) != 1:
            bad(f"S1 quote found in {len(hits)} chunks of {e['source']}: {e['quote']!r}")
        n += 1
    gold_s1 = {tuple(x) for x in gold["s1"]}
    for x in neg["s1"]:
        src = x["source"].split("/", 1)[1]
        hits = [c for c in adr_chunks(src) if x["quote"] in c]
        if len(hits) != 1:
            bad(f"negative quote found in {len(hits)} chunks of {src}: {x['quote']!r}")
        if tuple(x["fact"]) in gold_s1:
            bad(f"negative is also a gold fact: {x['fact']}")
        n += 1
    raw = {"issues.json": (DATA / "issues.json").read_text(), "git_log.txt": (DATA / "git_log.txt").read_text()}
    for x in neg["s0"]:
        if x["quote"] not in raw[x["source"]]:
            bad(f"S0 negative quote not in {x['source']}: {x['quote']!r}")
        n += 1
    print(f"  {n} quotes checked ({len(ev)} gold, {len(neg['s1'])} S1 negatives, {len(neg['s0'])} S0 negatives)")


# ---- engine helpers -----------------------------------------------------------------------------
def offline_engine(home: Path, categorizer=None) -> Engine:
    cfg = Config(home=home, domain=DOMAIN, overrides={
        "embed_provider": "hash", "embed_dim": 256, "llm_base_url": NO_SERVER, "embed_base_url": NO_SERVER,
        "decision_model": None})
    cfg.save()
    eng = Engine(cfg, live=False, replay_only=False, categorizer=categorizer)
    eng.llm.chat_json = _no_model   # belt and braces: S1 is replaced below, so this must never run
    return eng


def _no_model(*a, **k):
    raise RuntimeError("check_gold.py must not call a model")


def ingest_all(eng: Engine) -> list[dict]:
    steps = [("github_issues", DATA / "issues.json"), ("git_log", DATA / "git_log.txt")] + \
            [("adr", p) for p in sorted((DATA / "adr").glob("*.md"))]
    return [{"file": f.name, **eng.ingest_file(f, kind)} for kind, f in steps]


def accepted_facts(eng: Engine) -> set[str]:
    out = set()
    for a in eng.conn.execute(
            "SELECT a.*, s.class sc, s.canonical_key sk, s.label sl, o.class oc, o.canonical_key ok, o.label ol "
            "FROM assertion a JOIN entity s ON s.id=a.subject LEFT JOIN entity o ON o.id=a.object AND a.object_is_entity "
            "WHERE a.status='accepted' AND a.retracted_at IS NULL"):
        so = _ref_str(eng, a["sc"], a["sk"], a["sl"])
        ob = _ref_str(eng, a["oc"], a["ok"], a["ol"]) if a["object_is_entity"] else "lit:" + _norm(a["object"])
        out.add(_fact_str(eng, so, a["predicate"], ob))
    return out


def fstr(eng: Engine, fact) -> str:
    s, p, o = fact
    return _fact_str(eng, _gold_str(eng, s), p, _gold_str(eng, o))


def quarantine_reasons(runs: list[dict]) -> dict:
    tot: dict[str, int] = {}
    for r in runs:
        for k, v in r.get("quarantine_reasons", {}).items():
            tot[k] = tot.get(k, 0) + v
    return tot


# ---- 3. S0-only run -----------------------------------------------------------------------------
def check_s0(gold, neg) -> None:
    print("[3] S0-only offline run (mappers; S1 disabled; no categorizer)")
    tmp = Path(tempfile.mkdtemp(prefix="gold50-s0-"))
    try:
        eng = offline_engine(tmp)
        eng.s1.extract = lambda text, doc, preds=None, discover=False: []
        runs = ingest_all(eng)
        acc = accepted_facts(eng)
        missing = [g for g in gold["s0"] if fstr(eng, g) not in acc]
        recall = round(1 - len(missing) / len(gold["s0"]), 3)
        print(f"  S0 recall {recall} ({len(gold['s0']) - len(missing)}/{len(gold['s0'])}); "
              f"accepted assertions {len(acc)}; quarantine reasons {quarantine_reasons(runs)}")
        for g in missing:
            bad(f"S0 gold fact not produced by the mappers: {g}")
        for x in neg["s0"]:
            emitted = fstr(eng, x["fact"]) in acc
            tag = "emitted (known false positive)" if emitted else "not emitted"
            print(f"  S0 negative {x['fact'][0]} fixes {x['fact'][2]}: {tag}")
            if emitted != bool(x.get("mapper_emits")):
                bad(f"mapper_emits flag wrong for {x['fact']}: mapper emits={emitted}")
        eng.close()
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


# ---- 4. oracle run ------------------------------------------------------------------------------
class GoldCategorizer:
    """Answers triage from gold.yaml and every support question with yes. Not a model."""
    available = True

    def __init__(self, triage: dict):
        self.triage = triage

    def decide(self, state: str, questions: dict) -> dict:
        out = {}
        for k, q in questions.items():
            if q["type"] == "choice":
                m = re.search(r'"number": (\d+)', state)
                label = self.triage.get(f"#{m.group(1)}") if m else None
                label = label or next(iter(q["criteria"]))
                out[k] = {"choice": label, "probabilities": {c: (0.99 if c == label else 0.005) for c in q["criteria"]}}
            else:
                out[k] = {"noul": 0.99}
        return out


def oracle_extract(schema, by_doc: dict):
    def ref(spec: str) -> Ref:
        cls, name = split_ref(spec)
        return Ref(cls, key=schema.extract_key(cls, name), label=name)

    def extract(text: str, doc: Ref | None, preds=None, discover=False) -> list[Candidate]:
        out = []
        for fact, quote, modality in by_doc.get(doc.key if doc else None, []):
            if quote in text:
                s, p, o = fact
                out.append(Candidate(ref(s), p, ref(o), quote=quote, origin="s1", modality=modality))
        return out
    return extract


def check_oracle(schema, gold, ev, neg) -> dict:
    print("[4] oracle offline run (S1 = gold facts + non-factual negatives; categorizer = gold triage)")
    by_doc: dict[str, list] = {}
    for e in ev:
        key = re.search(r"adr-0*(\d+)", e["source"]).group(1)
        by_doc.setdefault(f"ADR-{key}", []).append((e["fact"], e["quote"], "factual"))
    n_nonfactual = 0
    for x in neg["s1"]:
        if x["modality"] in ("negated", "hypothetical", "counterfactual"):
            key = re.search(r"adr-0*(\d+)", x["source"]).group(1)
            by_doc.setdefault(f"ADR-{key}", []).append((x["fact"], x["quote"], x["modality"]))
            n_nonfactual += 1
    tmp = Path(tempfile.mkdtemp(prefix="gold50-oracle-"))
    try:
        eng = offline_engine(tmp, categorizer=GoldCategorizer(gold["triage"]))
        eng.s1.extract = oracle_extract(schema, by_doc)
        runs = ingest_all(eng)
        res = evaluate(eng, DOMAIN / "gold.yaml")
        cq = query.run_cqs(eng)
        print(f"  quarantine reasons {quarantine_reasons(runs)}")
        keys = ["s0_recall", "s1_precision", "s1_recall", "s1_accepted", "triage_accuracy", "triage_coverage",
                "provenance_completeness", "required_fields_complete", "cq_coverage", "cq_failed",
                "non_factual_routed", "threshold_failures"]
        print("  " + json.dumps({k: res[k] for k in keys}, ensure_ascii=False))
        for r in cq["results"]:
            if not r["passed"]:
                bad(f"CQ {r['id']} fails with oracle extraction: {r.get('got') or r.get('error')} want {r.get('want')}")
        if res["s1_recall"] != 1.0 or res["s1_precision"] != 1.0:
            bad(f"oracle S1 precision/recall should be 1.0, got {res['s1_precision']}/{res['s1_recall']}")
        if res["non_factual_routed"] < n_nonfactual:
            bad(f"only {res['non_factual_routed']} of {n_nonfactual} non-factual negatives routed to proposals")
        eng.close()
        return res
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


# ---- live audit ---------------------------------------------------------------------------------
def audit(home: Path, gold, neg) -> None:
    print(f"[live] auditing store at {home}")
    cfg = Config.load(home, DOMAIN)
    cfg.overrides.update({"embed_provider": "hash", "embed_dim": cfg.embed_dim})  # reading only; no embedding calls
    eng = Engine(cfg, read_only=True, embedder=_DimOnly(cfg.embed_dim))
    acc = accepted_facts(eng)
    wrong = [x for x in neg["s1"] if fstr(eng, x["fact"]) in acc]
    missing = [g for g in gold["s1"] if fstr(eng, g) not in acc]
    print(f"  S1 negatives accepted as facts: {len(wrong)}/{len(neg['s1'])}")
    for x in wrong:
        print(f"    {x['modality']:<14} {x['fact']}  <- {x['quote']!r}")
    by_pred: dict[str, list[int]] = {}
    for g in gold["s1"]:
        by_pred.setdefault(g[1], [0, 0])[1] += 1
        if fstr(eng, g) in acc:
            by_pred[g[1]][0] += 1
    print("  S1 recall by predicate: " + ", ".join(f"{p} {a}/{n}" for p, (a, n) in sorted(by_pred.items())))
    for g in missing:
        print(f"    missing {g}")
    eng.close()


class _DimOnly:
    def __init__(self, dim: int):
        self.dim, self.ident = dim, "audit"

    def embed(self, texts):
        raise RuntimeError("audit does not embed")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--home", type=Path, help="store built live from this domain (read-only audit)")
    ap.add_argument("--static-only", action="store_true", help="skip the offline engine runs")
    a = ap.parse_args()
    schema = SCHEMA
    gold, cqs, ev, neg = load("gold.yaml"), load("cqs.yaml"), load("s1_evidence.yaml"), load("negatives.yaml")
    check_yaml(schema, gold, cqs, ev, neg)
    check_quotes(gold, ev, neg)
    if not a.static_only:
        check_s0(gold, neg)
        check_oracle(schema, gold, ev, neg)
    if a.home:
        audit(a.home, gold, neg)
    print(f"\n{'ALL CHECKS PASSED' if not problems else f'{len(problems)} PROBLEM(S)'}")
    return 0 if not problems else 1


if __name__ == "__main__":
    sys.exit(main())
