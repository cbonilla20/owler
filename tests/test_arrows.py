"""What a diagram arrow states is configured per source (decision 57): by label, by style, or a default; an arrow
can be skipped or reversed. Without rules every arrow is dependsOn, as before. Offline."""

import shutil
from pathlib import Path

import pytest
import yaml

from owler.blocks import facts
from owler.config import Config
from owler.engine import Engine
from owler.schema import ArrowsDef, load_schema

DOMAIN = Path(__file__).resolve().parents[1] / "examples" / "software-gold50"

DOC = """# Flow

```mermaid
flowchart LR
    api[API server] -->|reads| db[(Postgres)]
    api -- contains --> auth[Auth module]
    api -.-> log[Log shipper]
    web[Web app] ==> api
    web -. "polls" .-> api
    ui[UI] -->|Sends events to| bus[Event bus] --> worker[Worker]
```
"""

RULES = {"default": "linksTo", "styles": {"dotted": "none", "thick": "dependsOn"},
         "labels": {"reads": "dependsOn", "contains": {"predicate": "partOf", "reverse": True},
                    "sends events to": "none"}}


def test_arrow_rules_by_label_style_and_default():
    plain = {(f.subject, f.predicate, f.object) for f in facts(DOC)}
    assert plain == {("API server", "dependsOn", "Postgres"), ("API server", "dependsOn", "Auth module"),
                     ("API server", "dependsOn", "Log shipper"), ("Web app", "dependsOn", "API server"),
                     ("UI", "dependsOn", "Event bus"), ("Event bus", "dependsOn", "Worker")}
    ruled = {(f.subject, f.predicate, f.object) for f in facts(DOC, ArrowsDef.model_validate(RULES))}
    assert ruled == {("API server", "dependsOn", "Postgres"),          # label
                     ("Auth module", "partOf", "API server"),          # label, reversed
                     ("Web app", "dependsOn", "API server"),           # thick style
                     ("Event bus", "linksTo", "Worker")}               # default; dotted and "sends events to" skipped


def test_arrow_rules_from_schema_reach_the_store(tmp_path):
    dom = tmp_path / "dom"
    shutil.copytree(DOMAIN, dom, ignore=shutil.ignore_patterns("data", "s1_cache.jsonl", "__pycache__"))
    sch = yaml.safe_load((dom / "schema.yaml").read_text())
    sch["sources"]["doc"] = {"format": "markdown", "blocks": {"arrows": RULES}}
    (dom / "schema.yaml").write_text(yaml.safe_dump(sch, sort_keys=False))
    eng = Engine(Config(home=tmp_path / "h", domain=dom, embed_provider="hash", embed_dim=256))
    try:
        r = eng.ingest_bytes(DOC.encode(), "file:flow.md", "doc")
        got = {(x["s"], x["p"], x["o"]) for x in eng.conn.execute(
            "SELECT s.label s, a.predicate p, o.label o FROM assertion a JOIN entity s ON s.id=a.subject "
            "JOIN entity o ON o.id=a.object WHERE a.status='accepted'").fetchall()}
        assert ("Auth module", "partOf", "API server") in got and ("Event bus", "linksTo", "Worker") in got
        assert r["block_facts"] == r["accepted"] == 4
    finally:
        eng.close()
    sch["sources"]["doc"]["blocks"]["arrows"]["labels"]["feeds"] = "supersedes"
    (dom / "schema.yaml").write_text(yaml.safe_dump(sch, sort_keys=False))
    with pytest.raises(ValueError, match="arrow predicate supersedes must link Component to Component"):
        load_schema(dom / "schema.yaml")
