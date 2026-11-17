"""Path and filtered neighbourhood (decision 85), in Python and over MCP. Offline, on the golden store."""

import asyncio
import json
from pathlib import Path

from owler import graph, query
from owler.config import Config
from owler.mcp_server import build_server
from owler.store import Store

DOMAIN = Path(__file__).resolve().parents[1] / "examples" / "software-gold50"


def test_path_filters_and_mcp_contract(golden_store):
    st = Store(Config.load(golden_store, DOMAIN), read_only=True)
    try:
        p = graph.path(st, "#33", "@heidi", max_depth=6)   # through people, teams, components
        assert p["found"] and p["length"] >= 2, p
        assert p["steps"][0]["from"]["key"] == "#33" and p["steps"][-1]["to"]["key"] == "@heidi"
        assert all(s["evidence"]["quote"] for s in p["steps"])
        for a, b in zip(p["steps"], p["steps"][1:]):
            assert a["to"]["id"] == b["from"]["id"]
        sup = graph.path(st, "ADR-3", "ADR-10", predicates=["supersedes"])
        assert sup["found"] and {s["predicate"] for s in sup["steps"]} == {"supersedes"}
        assert all(s["direction"] == "backward" for s in sup["steps"])       # ADR-10 supersedes ... ADR-3
        assert not graph.path(st, "ADR-3", "@heidi", predicates=["supersedes"])["found"]
        assert "error" in graph.path(st, "ADR-3", "nothing-like-this")

        full = query.entity_view(st, "ADR-7", "Decision")
        only = query.entity_view(st, "ADR-7", "Decision", predicates=["supersedes"])
        assert only["outgoing"] and {f["predicate"] for f in only["outgoing"] + only["incoming"]} == {"supersedes"}
        assert len(only["outgoing"]) < len(full["outgoing"])
        comp = query.entity_view(st, "ADR-7", "Decision", classes=["Component"])
        assert all(isinstance(f["object"], dict) and f["object"]["class"] == "Component" for f in comp["outgoing"])
        nb = query.entity_view(st, "ADR-3", "Decision", predicates=["supersedes"], depth=3)["neighbourhood"]
        assert {n["class"] for n in nb["nodes"]} == {"Decision"} and max(n["distance"] for n in nb["nodes"]) >= 2
        assert all(e["predicate"] == "supersedes" for e in nb["edges"])

        server = build_server(st)
        res = asyncio.run(server.call_tool("owler_path", {"source": "ADR-3", "target": "ADR-10",
                                                          "predicates": ["supersedes"]}))
        assert not res.is_error and json.loads(res.content[0].text)["length"] == sup["length"]
        res = asyncio.run(server.call_tool("owler_entity", {"ref": "ADR-7", "predicates": ["supersedes"], "depth": 2}))
        assert not res.is_error and "neighbourhood" in json.loads(res.content[0].text)
    finally:
        st.close()
