"""Changelog sources (decision 56): Keep a Changelog headings and bullets become Release facts by a parser (S0),
with verbatim quotes, no model call and no invented keys. Offline."""

import shutil
from pathlib import Path

import pytest
import yaml

from owler import query
from owler.changelog import facts
from owler.config import Config
from owler.engine import Engine
from owler.schema import load_schema

DOMAIN = Path(__file__).resolve().parents[1] / "examples" / "software-gold50"

LOG = """# Changelog

All notable changes to this project are documented here.

## [Unreleased]

### Added

- **Bulk export**: write every report to Parquet
  in one call (#51).

## [v1.2.0] - 2024-03-01

### Fixed

- Crash on empty input (#45, ADR-12)
  * nested detail line
- Retry when the lock is busy

Some paragraph after the list.

```
- not an entry, a code block line
```

## 1.1.0 (2024-01-15)

### Changed

- Search uses the new index (#40)

## [1.0.0] - 2023-12-01

- First release
"""


def test_parser_reads_releases_changes_and_references():
    got = facts(LOG, {"Issue": r"#\d+", "Decision": r"ADR-\d+"})
    assert all(LOG[f.pos:f.pos + len(f.quote)] == f.quote for f in got)          # every quote is verbatim
    by = {}
    for f in got:
        by.setdefault((f.release, f.predicate), []).append(f.value)
    assert by[("Unreleased", "change")] == ["Added: **Bulk export**: write every report to Parquet in one call (#51)."]
    assert by[("1.2.0", "releasedOn")] == ["2024-03-01"] and by[("1.1.0", "releasedOn")] == ["2024-01-15"]
    assert by[("1.2.0", "change")] == ["Fixed: Crash on empty input (#45, ADR-12) nested detail line",
                                      "Fixed: Retry when the lock is busy"]          # code block and paragraph not entries
    assert by[("1.0.0", "change")] == ["First release"]
    assert [(r, v) for (r, p), vs in by.items() if p == "follows" for v in vs] == \
        [("Unreleased", "1.2.0"), ("1.2.0", "1.1.0"), ("1.1.0", "1.0.0")]
    assert sorted(by[("1.2.0", "mentions")]) == ["#45", "ADR-12"] and by[("Unreleased", "mentions")] == ["#51"]


def test_changelog_source_ingests_without_model_and_links_issues(tmp_path):
    dom = tmp_path / "dom"
    shutil.copytree(DOMAIN, dom, ignore=shutil.ignore_patterns("data", "s1_cache.jsonl", "__pycache__"))
    sch = yaml.safe_load((dom / "schema.yaml").read_text())
    sch["extends"] = ["core", "changelog"]
    sch["predicates"]["mentions"] = {"description": "The changelog entry refers to the issue or decision.",
                                     "domain": "Release", "range": ["Issue", "Decision"]}
    sch["sources"]["changelog"] = {"format": "markdown", "changelog": True}
    (dom / "schema.yaml").write_text(yaml.safe_dump(sch, sort_keys=False))
    eng = Engine(Config(home=tmp_path / "h", domain=dom, embed_provider="hash", embed_dim=256))
    eng.llm.chat_json = lambda *a, **k: pytest.fail("a changelog source must not call the extractor")
    try:
        r = eng.ingest_bytes(LOG.encode(), "file:CHANGELOG.md", "changelog")
        assert r["changelog_facts"] == r["accepted"] == 15 and not r.get("changelog_unplaced")
        rows = eng.conn.execute(
            "SELECT s.canonical_key s, a.predicate p, coalesce(o.canonical_key, a.object) o FROM assertion a "
            "JOIN entity s ON s.id=a.subject LEFT JOIN entity o ON o.id=a.object AND a.object_is_entity "
            "WHERE a.status='accepted'").fetchall()
        got = {(x["s"], x["p"], x["o"]) for x in rows}
        assert {("1.2.0", "follows", "1.1.0"), ("1.2.0", "releasedOn", "2024-03-01"), ("1.2.0", "mentions", "#45"),
                ("1.2.0", "mentions", "ADR-12"), ("Unreleased", "mentions", "#51")} <= got
        keys = {x["canonical_key"] for x in eng.conn.execute("SELECT canonical_key FROM entity").fetchall()}
        assert keys == {"Unreleased", "1.2.0", "1.1.0", "1.0.0", "#51", "#45", "#40", "ADR-12"}   # nothing invented
        assert query.verify(eng)["provenance_completeness"] == 1.0
    finally:
        eng.close()
    (tmp_path / "bad.yaml").write_text("version: x\nclasses: {}\npredicates: {}\n"
                                       "sources: {d: {format: markdown, changelog: true}}\n")
    with pytest.raises(ValueError, match="changelog: true needs"):
        load_schema(tmp_path / "bad.yaml")


def test_owler_ingests_its_own_changelog_with_stable_release_keys(tmp_path):
    """Roadmap step 17: CHANGELOG.md is in the layout Owler parses; every version is a Release, nothing is invented."""
    import re

    log = (DOMAIN.parents[1] / "CHANGELOG.md").read_text()
    dom = tmp_path / "dom"
    dom.mkdir()
    (dom / "schema.yaml").write_text("version: c1\nextends: [changelog]\nclasses: {}\npredicates: {}\n"
                                     "sources: {changelog: {format: markdown, changelog: true}}\n")
    eng = Engine(Config(home=tmp_path / "h", domain=dom, embed_provider="hash", embed_dim=256))
    eng.llm.chat_json = lambda *a, **k: pytest.fail("a changelog source must not call the extractor")
    try:
        r = eng.ingest_bytes(log.encode(), "file:CHANGELOG.md", "changelog")
        versions = set(re.findall(r"^## \[(\d+\.\d+\.\d+|Unreleased)\]", log, re.MULTILINE))
        keys = {x["canonical_key"] for x in eng.conn.execute("SELECT canonical_key FROM entity").fetchall()}
        assert keys == versions and "0.5.0" in keys
        assert r["accepted"] == r["changelog_facts"] and not r.get("quarantined") and not r.get("changelog_unplaced")
        entries = len(re.findall(r"^- ", log, re.MULTILINE))
        assert eng.conn.execute("SELECT count(*) FROM assertion WHERE predicate='change'").fetchone()[0] == entries
        assert query.verify(eng)["provenance_completeness"] == 1.0
    finally:
        eng.close()
