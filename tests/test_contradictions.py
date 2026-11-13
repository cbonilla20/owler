"""Contradictions and stale documents across sources (decision 60, scenario S8). Offline: the extractor is a stub
that answers from the text, so the test controls exactly what each document states."""

import json
import shutil
from pathlib import Path

from typer.testing import CliRunner

from owler import contradictions
from owler.cli import app
from owler.config import Config
from owler.engine import Engine
from owler.ids import new_id

DOMAIN = Path(__file__).resolve().parents[1] / "examples" / "software-gold50"

OLD = """# ADR-90: Cache report pages

Status: Superseded

## Decision
The API server depends on the Page cache. The Report renderer depends on the Page cache.
"""
NEW = """# ADR-91: Render reports on demand

Status: Accepted

## Decision
This decision supersedes ADR-90. The API server does not depend on the Page cache.
The Report renderer depends on the Object store.
"""

FACTS = {  # sentence -> (subject class, subject, predicate, object class, object, modality)
    "The API server depends on the Page cache.": ("Component", "API server", "dependsOn", "Component", "Page cache", "factual"),
    "The Report renderer depends on the Page cache.": ("Component", "Report renderer", "dependsOn", "Component", "Page cache", "factual"),
    "This decision supersedes ADR-90.": ("Decision", "ADR-91", "supersedes", "Decision", "ADR-90", "factual"),
    "The API server does not depend on the Page cache.": ("Component", "API server", "dependsOn", "Component", "Page cache", "negated"),
    "The Report renderer depends on the Object store.": ("Component", "Report renderer", "dependsOn", "Component", "Object store", "factual"),
}


def stub(system, user, schema, name="out"):
    text = user.split("Text:\n", 1)[-1]
    return {"facts": [{"subject_class": sc, "subject": s, "predicate": p, "object_class": oc, "object": o,
                       "modality": m, "quote": q} for q, (sc, s, p, oc, o, m) in FACTS.items() if q in text]}


def _by(r, kind):
    return {(c["subject"], c["predicate"], c.get("object")): c for c in r["results"] if c["kind"] == kind}


def test_denials_stale_documents_and_one_value_conflicts(tmp_path):
    dom = tmp_path / "dom"
    shutil.copytree(DOMAIN, dom, ignore=shutil.ignore_patterns("data", "s1_cache.jsonl", "__pycache__"))
    home = tmp_path / "h"
    eng = Engine(Config(home=home, domain=dom, embed_provider="hash", embed_dim=256), decision=False)
    eng.cfg.save()
    eng.llm.chat_json = stub
    try:
        eng.ingest_bytes(OLD.encode(), "file:adr-0090-cache.md", "adr")
        eng.ingest_bytes(NEW.encode(), "file:adr-0091-on-demand.md", "adr")
        r = contradictions.find(eng)
        neg = _by(r, "negated")
        assert set(neg) == {("Component:API server", "dependsOn", "Component:Page cache")}
        n = next(iter(neg.values()))
        assert n["verdict"] == "denied by a newer document"
        assert n["stated"][0]["document"] == "Decision:ADR-90" and n["denied"]["document"] == "Decision:ADR-91"
        assert n["denied"]["quote"] == "The API server does not depend on the Page cache."

        stale = _by(r, "superseded_source")
        assert set(stale) == {("Component:API server", "dependsOn", "Component:Page cache"),
                              ("Component:Report renderer", "dependsOn", "Component:Page cache")}
        rr = stale[("Component:Report renderer", "dependsOn", "Component:Page cache")]
        assert rr["replaced_by"] == ["Decision:ADR-91"] and rr["verdict"] == "changed"
        assert [x["object"] for x in rr["newer"]] == ["Component:Object store"]
        assert stale[("Component:API server", "dependsOn", "Component:Page cache")]["verdict"] == "not restated"
        assert not any(c["subject"].startswith("Decision:") for c in r["results"])   # document facts are history

        sid = eng.conn.execute("SELECT id FROM entity WHERE canonical_key='ADR-91'").fetchone()["id"]
        eng.conn.execute("INSERT INTO assertion(id, namespace, subject, predicate, object, object_is_entity, kind,"
                         " status, schema_ver, origin) VALUES(?,?,?,?,?,false,'fact','accepted','1','s0')",
                         (new_id("A"), eng.cfg.namespace, sid, "title", "A second title"))   # as after a merge
        conflict = contradictions.find(eng)["by_kind"]
        assert conflict == {"negated": 1, "superseded_source": 2, "one_value_conflict": 1}
    finally:
        eng.close()
    out = CliRunner().invoke(app, ["--home", str(home), "--domain", str(dom), "--json", "contradictions"])
    assert out.exit_code == 2 and json.loads(out.stdout)["contradictions"] == 4
