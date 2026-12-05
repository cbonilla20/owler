"""The workspace (decision 108): one ontology per folder under ~/.owler, picked by name, served together over MCP."""

import asyncio
import json
import shutil
import subprocess
import sys

import duckdb
import pytest
from typer.testing import CliRunner

from owler import workspace as ws
from owler.cli import app
from owler.mcp_server import build_server


@pytest.fixture
def wsroot(tmp_path, monkeypatch, golden_store):
    root = tmp_path / "ws"
    root.mkdir()
    shutil.copytree(golden_store, root / "gold")
    monkeypatch.setenv("OWLER_WORKSPACE", str(root))
    monkeypatch.delenv("OWLER_HOME", raising=False)
    monkeypatch.delenv("OWLER_DOMAIN", raising=False)
    return root


def cli(*args):
    r = CliRunner().invoke(app, ["--json", *args])
    return r.exit_code, (json.loads(r.stdout) if r.stdout.strip() else None)


def test_name_picks_the_store_from_any_folder(wsroot, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    code, out = cli("-w", "gold", "stats")
    assert code == 0 and out["entities"] > 0
    assert not (tmp_path / ".owler").exists()                     # nothing is written into the current folder
    code, out = cli("-w", "../escape", "stats")
    assert code == 1 and "bad ontology name" in out["error"]
    code, out = cli("--home", str(wsroot / "gold"), "-w", "other", "stats")   # --home beats -w
    assert code == 0 and out["entities"] > 0


def test_list_and_import(wsroot, golden_store, tmp_path):
    (wsroot / "not-a-store").mkdir()
    code, out = cli("workspace", "list")
    assert code == 0 and [o["name"] for o in out["ontologies"]] == ["gold"]
    gold = out["ontologies"][0]
    assert gold["state"] == "ready" and gold["assertions"] > 0 and "Decision" in gold["classes"]

    dom = tmp_path / "mydomain"
    shutil.copytree(ws.paths.reference_domain(), dom, ignore=shutil.ignore_patterns("data", "*.jsonl"))
    old = tmp_path / "old-store"
    shutil.copytree(golden_store, old)
    code, out = cli("workspace", "import", str(old), "--as", "mine", "--domain", str(dom))
    assert code == 0 and out["domain_copied"] and old.exists()
    saved = json.loads((wsroot / "mine" / "config.json").read_text())
    assert saved["home"] == str(wsroot / "mine") and saved["domain"] == str(wsroot / "mine" / "domain")
    assert (wsroot / "mine" / "domain" / "schema.yaml").exists()
    code, out = cli("workspace", "import", str(old), "--as", "mine")
    assert code == 1 and "already exists" in out["error"]


def test_a_store_held_by_a_writer_is_listed_as_locked(wsroot):
    db = wsroot / "gold" / "owler.db"
    code = "import duckdb,sys,time; c=duckdb.connect(sys.argv[1]); print('held', flush=True); time.sleep(30)"
    holder = subprocess.Popen([sys.executable, "-c", code, str(db)], stdout=subprocess.PIPE, text=True)
    try:
        assert holder.stdout.readline().strip() == "held"           # another process holds the write lock
        assert ws.describe("gold", wsroot)["state"] == "locked"
        with pytest.raises(ws.WorkspaceError, match="another owler process"):
            ws.import_store(wsroot / "gold", "copy", base=wsroot)
    finally:
        holder.kill()
        holder.wait()


def _call(server, name, args):
    try:
        res = asyncio.run(server.call_tool(name, args))
    except Exception as e:  # noqa: BLE001 - the SDK raises ToolError when called in process
        return True, str(e)
    return res.is_error, res.content[0].text


def test_mcp_serves_the_whole_workspace(wsroot):
    server = build_server(None, workspace=wsroot)
    tools = {t.name: t for t in asyncio.run(server.list_tools())}
    assert "owler_ontologies" in tools and "owler_search" in tools
    assert not any(n.startswith(("find_", "get_")) for n in tools)    # schema-generated tools need one store
    assert "ontology" in tools["owler_entity"].input_schema["properties"]

    err, text = _call(server, "owler_ontologies", {})
    assert not err and [o["name"] for o in json.loads(text)["ontologies"]] == ["gold"]
    err, text = _call(server, "owler_entity", {"ref": "ADR-7"})       # one ontology: the name may be left out
    assert not err and json.loads(text)["entity"]["key"] == "ADR-7"

    shutil.copytree(wsroot / "gold", wsroot / "second")
    err, text = _call(server, "owler_entity", {"ref": "ADR-7"})
    assert err and "name the ontology" in text
    err, text = _call(server, "owler_entity", {"ref": "ADR-7", "ontology": "second"})
    assert not err and json.loads(text)["entity"]["key"] == "ADR-7"
    err, text = _call(server, "owler_stats", {"ontology": "nope"})
    assert err and "available: gold, second" in text

    # the server holds no store between calls: a writer can open it right away
    duckdb.connect(str(wsroot / "gold" / "owler.db")).close()


def test_mcp_workspace_mode_refuses_review_tools(wsroot):
    with pytest.raises(ValueError, match="one store"):
        build_server(None, allow_review=True, workspace=wsroot)
