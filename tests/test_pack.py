"""Context pack (decision 87): budget, ranking, audience views, MCP resource. Offline, on the golden store."""

import asyncio
from pathlib import Path

from owler import audience, pack
from owler.config import Config
from owler.mcp_server import build_server
from owler.store import Store

DOMAIN = Path(__file__).resolve().parents[1] / "examples" / "software-gold50"


def test_pack_stays_under_budget_and_cites_quotes(golden_store):
    st = Store(Config.load(golden_store, DOMAIN), read_only=True)
    try:
        small, big = pack.build(st, 800), pack.build(st, 30000)
        for p in (small, big):
            assert p["tokens"] <= p["max_tokens"] and pack.tokens(p["markdown"]) == p["tokens"]
            assert len(p["jsonld"]["@graph"]) == p["entities"]
            assert all(f["prov:value"] and f["dcterms:source"] for n in p["jsonld"]["@graph"] for f in n["o:facts"])
        assert 0 < small["entities"] < big["entities"] and small["facts"] < big["facts"]
        first = small["markdown"].split("\n## ", 2)[1].splitlines()[0]
        assert first.split(" (")[0] in big["markdown"]                     # the top entity is in both
        res = asyncio.run(build_server(st).read_resource(f"owler://{DOMAIN.name}/internal"))
        assert "Owler context pack" in next(iter(res)).content
        none = pack.build(audience.view(st, "customer"), 30000)            # the golden schema marks nothing
        assert none["entities"] == 0 and "audience customer" in none["markdown"]
    finally:
        st.close()
