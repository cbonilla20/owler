"""Entity resolution guards (decision 55): code-like names and sibling names never join by embedding; the per-class
`merge` policy in schema.yaml overrides the thresholds or turns embedding joins off. Offline."""

from pathlib import Path

from owler.align import Resolver, is_identifier, siblings
from owler.config import Config
from owler.engine import Engine
from owler.schema import ClassDef, MergeDef, Schema

DOMAIN = Path(__file__).resolve().parents[1] / "examples" / "software-gold50"


class SameVector:
    """Every name gets the same vector: similarity 1.0, so only the guards and the policy decide."""
    dim = 256

    def embed(self, texts):
        return [[1.0] + [0.0] * (self.dim - 1) for _ in texts]


def test_identifier_and_sibling_names():
    for a, b in [("g_web", "Web tools"), ("data/parquet", "data/ JSON"), ("backend /api", "Gateway")]:
        assert is_identifier(a) or is_identifier(b), (a, b)
    for a, b in [("Quality Screener", "Momentum Screener"), ("OverviewTab", "TrendsTab"),
                 ("CardList.tsx", "CardItem.tsx"), ("Embedding service", "Ingestion service")]:
        assert siblings(a, b), (a, b)
    for a, b in [("Postgres", "PostgreSQL"), ("DuckDB", "DuckDB store"), ("MCP server", "MCP Server"),
                 ("Node.js", "NodeJS"), ("Review queue", "review queues"), ("S3 bucket", "Amazon S3 bucket")]:
        assert not (is_identifier(a) or is_identifier(b) or siblings(a, b)), (a, b)


def test_resolver_applies_guards_and_class_policy(tmp_path):
    cfg = Config(home=tmp_path / "h", domain=DOMAIN)
    cfg.override(embed_provider="hash", embed_dim=256)
    cfg.save()
    eng = Engine(cfg, replay_only=True, decision=False)
    try:
        emb = SameVector()
        for i, name in enumerate(["Quality Screener", "g_web", "Postgres", "Storage layer"]):
            eng._create_entity(f"E{i}", "Component", None, name, emb.embed([name])[0], "R0")
        res = Resolver(eng.conn, cfg, eng.schema, emb)
        assert res.resolve("Component", None, "Momentum Screener").how == "new"          # sibling
        assert res.resolve("Component", None, "g_mem").how == "new"                      # identifier
        assert res.resolve("Component", None, "Postgres DB").how == "embedding"          # auto: 1.0, shared word
        assert res.resolve("Component", None, "PostgreSQL").how == "propose_new"         # no shared word: review

        eng.schema.classes["Component"].merge = MergeDef(propose=0.99, auto=1.0)
        assert res.resolve("Component", None, "Postgres DB").how == "embedding"
        eng.schema.classes["Component"].merge = MergeDef(embedding=False)
        assert res.resolve("Component", None, "Postgres DB").how == "new"
        assert res.resolve("Component", None, "storage layer").how == "alias"           # aliases always join
    finally:
        eng.close()


def test_merge_policy_is_validated():
    sc = Schema(version="t", classes={"A": ClassDef(merge=MergeDef(propose=0.9, auto=0.8)),
                                      "B": ClassDef(merge=MergeDef(propose=1.5))}, predicates={})
    errs = sc.validate_self()
    assert any("A: merge.auto is below merge.propose" in e for e in errs)
    assert any("B: merge.propose must be in (0, 1]" in e for e in errs)
