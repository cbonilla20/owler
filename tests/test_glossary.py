"""Glossary-backed names (decision 90): parser, aliases with language and code flags, the glossary check. Offline."""

from owler import glossary, query
from owler.config import Config
from owler.engine import Engine

GLOSSARY = """# Ledger glossary

## Ledger

The book of record of every posted entry, kept per legal entity.
Aliases: libro mayor (es), `ledger_v2`; GL

## Posting
A posting moves an amount between two accounts of the ledger.

```
## not a term
```
"""
SCHEMA = """version: g1
extends: [core, glossary]
classes:
  Concept: {description: a business term, glossary: true}
predicates: {}
sources:
  terms: {format: markdown, glossary: true}
  usage:
    format: csv
    map:
      - class: Component
        label: "{component}"
        facts: {partOf: {class: Component, label: "{system}"}}
      - class: Concept
        label: "{concept}"
        facts: {informs: {class: Component, label: "{component}"}}
"""


def test_parser_reads_terms_definitions_and_names():
    fs = glossary.facts(GLOSSARY)
    got = {(f.term, f.predicate, f.value) for f in fs}
    assert ("Ledger", "definition", "The book of record of every posted entry, kept per legal entity.") in got
    assert ("Posting", "definition", "A posting moves an amount between two accounts of the ledger.") in got
    aliases = {f.value: f.alias for f in fs if f.predicate == "alsoKnownAs"}
    assert aliases == {"libro mayor": {"raw": "libro mayor", "lang": "es", "code": False},
                       "ledger_v2": {"raw": "ledger_v2", "lang": None, "code": True},
                       "GL": {"raw": "GL", "lang": None, "code": False}}
    assert not any(f.term in ("Ledger glossary", "not a term") for f in fs)
    assert all(GLOSSARY[f.pos:f.pos + len(f.quote)] == f.quote for f in fs)


def test_glossary_names_resolve_and_missing_entries_are_flagged(tmp_path):
    dom = tmp_path / "dom"
    dom.mkdir()
    (dom / "schema.yaml").write_text(SCHEMA)
    (tmp_path / "glossary.md").write_text(GLOSSARY)
    (tmp_path / "usage.csv").write_text("component,system,concept\nPosting engine,Core,Posting\nReports,Core,Accrual\n")
    cfg = Config.load(tmp_path / "home", dom)
    cfg.embed_provider, cfg.embed_dim = "hash", 64
    eng = Engine(cfg, replay_only=True, decision=False)
    assert eng.ingest_file(tmp_path / "glossary.md", "terms")["accepted"] == 5
    eng.ingest_file(tmp_path / "usage.csv", "usage")
    view = query.entity_view(eng, "libro mayor", "Concept")                  # found by its Spanish name
    assert view["entity"]["label"] == "Ledger"
    assert {"name": "libro mayor", "lang": "es"} in view["entity"]["aliases"]
    assert {"name": "ledger_v2", "code": True} in view["entity"]["aliases"]
    assert query.search(eng, "ledger_v2")["results"][0]["label"] == "Ledger"
    gc = query.graph_check(eng, save=False)
    assert [(v["kind"], v["entity"]["label"]) for v in gc["results"]] == [("no_glossary_entry", "Accrual")]
    eng.close()
