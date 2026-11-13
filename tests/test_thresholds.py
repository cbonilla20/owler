"""Roadmap step 15: one resolver for every threshold, with the source of each value. Pure functions, no store."""

import pytest

from owler.config import Config
from owler.schema import load_schema
from owler.thresholds import DEFAULTS, effective, table

SCHEMA = """version: t1
extends: [core]
classes:
  Module: {description: a code module, merge: {propose: 0.9, auto: 0.99}}
predicates:
  definition: {domain: [Module], range: string, s1: true, support_min: 0.9}
sources: {}
"""


@pytest.fixture
def schema(tmp_path):
    (tmp_path / "schema.yaml").write_text(SCHEMA)
    return load_schema(tmp_path / "schema.yaml")


def test_precedence_schema_then_store_then_profile_then_default(schema):
    cfg = Config(embed_provider="hash", embed_dim=256)
    cfg.decision_thresholds, cfg.roles = {"support_min": 0.45}, {"categorizer": "sol_mlx"}
    assert effective(cfg, schema, "support_min").as_dict() == {"name": "support_min", "value": 0.45,
                                                               "source": "models profile (sol_mlx)"}
    assert effective(cfg, schema, "support_min", predicate="definition").source == "schema.yaml predicate definition"
    assert effective(cfg, schema, "support_min", predicate="dependsOn").value == 0.45        # no override there
    cfg.thresholds.support_min = 0.6
    assert (effective(cfg, schema, "support_min").value, effective(cfg, schema, "support_min").source) == \
        (0.6, "store config.json")
    assert effective(cfg, schema, "triage_min").as_dict()["source"] == "default"
    assert effective(cfg, schema, "merge_propose", cls="Module").value == 0.9
    assert effective(cfg, schema, "merge_propose", cls="Component").value == DEFAULTS["merge_propose"]
    assert cfg.support_min == 0.6 and cfg.triage_min == DEFAULTS["triage_min"]


def test_table_lists_every_global_value_and_each_schema_override(schema):
    t = table(Config(embed_provider="hash", embed_dim=256), schema)
    assert [e["name"] for e in t["global"]] == list(DEFAULTS)
    assert {(e["name"], e.get("predicate") or e.get("class")) for e in t["overrides"]} == \
        {("support_min", "definition"), ("merge_propose", "Module"), ("merge_auto", "Module")}
    with pytest.raises(KeyError):
        effective(Config(), schema, "nope")
