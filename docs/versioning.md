# Owler: versions, contracts and releases

Owler follows [Semantic Versioning 2.0](https://semver.org/) on its **public contracts**, not on its Python modules:
it is a tool, not a library. The version lives in one place, `src/owler/__init__.py` (`pyproject.toml` reads it), and
`owler --version` prints it. What changed per version: `CHANGELOG.md`. Why: `decisions.md`. Decision 68.

## Public contracts

A change to anything below is a **breaking change** when an existing user, script, agent or file stops working
without an edit on their side.

| Contract | What is covered | Where it is pinned |
|---|---|---|
| CLI | command names, flags, `--json` output keys, exit codes (0 ok, 1 error, 2 check failed, 3 dependency or version) | `tests/test_e2e.py` (agent CLI contract) |
| MCP | tool names, parameters, result keys; read-only unless `--allow-review` | `tests/test_e2e.py`, `tests/test_review_e2e.py`, `docs/mcp-testing.md` |
| Domain files a user writes | `schema.yaml` (with `extends`, `sources`, `merge`, `support_min`, ...), `mappers.py` signatures, `cqs.yaml`, `gold.yaml`, `shapes_extra.ttl` | `schema.py` validation, `tests/` |
| Models profile | `models.yaml` (`version`, `engines`, `roles`, engine kinds and their fields) | `roles.py` (strict: unknown fields are errors) |
| Store format | DuckDB tables, `meta.store_format` (now 3), migrations | `db.py` (`STORE_FORMAT`, `MIGRATIONS`), `tests/test_store_format.py` |
| Parquet snapshot | one file per table, `blobs.parquet`, `manifest.json` | `tests/test_store_format.py` |
| Recorded answers | `s1_cache.jsonl` keys (model, prompt, schema, input, template kwargs), `recorded-with.yaml` | `llm.py`, `categorizer.py`; a key change makes old recordings miss |

Not contracts: module and function names in `src/owler/`, the dashboard's HTML layout, report wording, log lines.

## Version numbers

- While the version is `0.y.z`: **minor** (`y`) for a breaking change or a new feature, **patch** (`z`) for fixes only.
  The changelog marks breaking lines with **Breaking:** and says what to do (for example "run `owler migrate`").
- **1.0.0** when all of these hold: the store format has migrations (done, decision 67); the CLI and MCP contracts above
  are pinned by tests (done for the agent surface); the default extractor is chosen on the frozen real-data set
  (roadmap step 2).
- A store-format change always comes with a migration and bumps `STORE_FORMAT`; readers refuse other formats.

## Release steps

1. Every commit that closes a decision adds its user-facing line under `## [Unreleased]` in `CHANGELOG.md`
   (Added / Changed / Fixed / Removed), with the decision number.
2. To release: rename `[Unreleased]` to `[x.y.z] - YYYY-MM-DD`, add a new empty `[Unreleased]`, set `__version__`,
   run `uv run pytest -q` and `uv run owler --json smoke`, commit, then tag: `git tag -a vx.y.z -m "Owler x.y.z"`.
3. Tags are local until the maintainer pushes them (`git push origin vx.y.z`); the README's install line pins the
   latest pushed tag.
