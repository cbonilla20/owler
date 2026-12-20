## What and why

<!-- The problem this solves and how. Link the issue: Fixes #N -->

## Checklist

- [ ] `uv run ruff check src tests scripts examples` and `uv run pytest -q` pass
- [ ] `uv run owler --json smoke` passes
- [ ] A change of behaviour has a row in `docs/decisions.md` and a line under `## [Unreleased]` in `CHANGELOG.md`
- [ ] A change to a public contract (CLI flags, `--json` keys, exit codes, MCP tools, domain files, profiles, store
      format) is marked **Breaking:** in the changelog with what to do (`docs/versioning.md`)
- [ ] A change to a prompt, the schema card or `examples/software-gold50/schema.yaml` re-records `s1_cache.jsonl`
      (`owler smoke --record`)
- [ ] No private documents, keys, machine paths or model servers added (models go in a profile)
