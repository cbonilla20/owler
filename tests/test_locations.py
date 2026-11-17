"""Locations (decision 92): locatedIn* facts checked against a database and a repository. Offline."""

import sqlite3
import subprocess

from owler import audience, locations
from owler.config import Config
from owler.engine import Engine
from owler.mcp_server import build_server

SCHEMA = """version: l1
extends: [core, locations]
classes:
  Component: {description: a part, visibility: customer}
predicates: {}
sources:
  where:
    format: csv
    visibility: customer
    map:
      - class: Component
        label: "{name}"
        facts: {locatedInTable: "{table}", locatedInRepo: "{repo}", locatedInPipeline: "{job}"}
"""


def test_locations_are_checked_and_stay_internal(tmp_path):
    import asyncio
    db = tmp_path / "wh.sqlite"
    c = sqlite3.connect(db)
    c.execute("CREATE TABLE invoices(id INTEGER)")
    c.commit()
    c.close()
    repo = tmp_path / "billing"
    (repo / "src").mkdir(parents=True)
    (repo / "src" / "invoice.py").write_text("x = 1\n")
    for args in (("init", "-q"), ("add", "."), ("-c", "user.email=t@e", "-c", "user.name=t", "commit", "-qm", "a")):
        subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True)
    (tmp_path / "where.csv").write_text(
        "name,table,repo,job\n"
        f"Invoices,{db}:invoices,billing:src/invoice.py,nightly-billing\n"
        f"Payments,{db}:payments,billing:src/payments.py,\n"
        f"Bad,{db}:x; DROP TABLE invoices,,\n")
    dom = tmp_path / "dom"
    dom.mkdir()
    (dom / "schema.yaml").write_text(SCHEMA)
    cfg = Config.load(tmp_path / "home", dom)
    cfg.embed_provider, cfg.embed_dim = "hash", 64
    eng = Engine(cfg, replay_only=True, decision=False)
    eng.ingest_file(tmp_path / "where.csv", "where")
    r = locations.locate(eng, repos={"billing": str(repo)})
    got = {(i["entity"]["label"], i["kind"]): i["ok"] for i in r["results"]}
    assert got == {("Invoices", "Table"): True, ("Invoices", "Repo"): True, ("Invoices", "Pipeline"): None,
                   ("Payments", "Table"): False, ("Payments", "Repo"): False, ("Bad", "Table"): False}
    assert r["failed"] == 3
    assert sqlite3.connect(db).execute("SELECT count(*) FROM invoices").fetchone() == (0,)   # nothing ran
    one = locations.locate(eng, "Invoices", check=False)
    assert one["locations"] == 3 and "ok" not in one["results"][0]
    view = audience.view(eng, "customer")                      # locations are internal by default
    names = {t.name for t in asyncio.run(build_server(view).list_tools())}
    assert "owler_locate" not in names
    assert view.conn.execute("SELECT count(*) n FROM assertion WHERE predicate LIKE 'locatedIn%'").fetchone()["n"] == 0
    eng.close()
