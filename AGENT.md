# owler

## Purpose
An ontology engine and harness that pairs a coding agent with a deterministic engine to turn raw project artifacts into an evidence-grounded knowledge graph—without semantic drift. The agent drafts the schema and mappers; the engine ingests, validates, and stores the facts. Developers and AI agents query the graph via CLI or MCP, with every answer anchored to a verifiable, verbatim quote.

## Architecture
Three extraction stages feed one gate and one store:
1. **S0 mappers** (deterministic) - `<domain>/mappers.py`, one `map_<source_kind>(record) -> list[Candidate]` per source kind
2. **S1 extraction** (LLM via oMLX) - facts from prose, each labelled with `modality`; only `factual` becomes an assertion. A **categorizer** (Decision-2.0-Sol-2B, in-process) scores candidates
3. **Filter chain** (`pipeline.py`: modality, self-loop, quote grounding) -> alignment / entity resolution -> **S2 gate** (structural + SHACL on the 1-hop delta)
4. **Store** - one DuckDB file plus content-addressed sources; Parquet snapshots for export/import; an `rdflib` view for SPARQL

The engine is domain-agnostic. A domain is a directory: `schema.yaml` (single source of truth; SHACL is compiled from it), `mappers.py`, optional `cqs.yaml`, `gold.yaml`, `shapes_extra.ttl`. **`examples/software-gold50/` is the reference domain for demo, smoke, tests and evaluation** (54 issues, 20 ADRs, 63 S1 / 324 S0 gold facts, negatives, 25 CQs). Tests share one golden store built from it (`tests/conftest.py`). Domain precedence: `--domain` > domain saved by `owler init` > `OWLER_DOMAIN` > `examples/software-gold50`.

## Tech Stack
- **Python 3.12 + uv** - core, behind small typed interfaces
- **Model servers: configuration, not code** (decision 52). Any OpenAI-compatible server for S1 and embeddings, any System One server for the categorizer. This machine's profile: `profiles/m4-omlx.yaml` (oMLX on :8999, MLX categorizer on :8000)
- **DuckDB + Parquet** - system of record and portable snapshots
- **rdflib + pySHACL** - SPARQL view and delta validation
- **torch / mlx** - optional extras (`owler[torch]`, `owler[mlx]`) for an in-process categorizer only
- **Typer + MCP Python SDK** - CLI and stdio MCP server

## Key Components
- **Models profile** (`~/.config/owler/models.yaml`, `OWLER_MODELS`, or the checkout's untracked `models.yaml`; templates in `profiles/`) - role-decoupled models (`s1_extractor`, `s1_discoverer`, `embedder`, `categorizer`). Never put a machine path, URL or model name in `src/`. Replay pins `examples/software-gold50/recorded-with.yaml`. Precedence: offline fallbacks < profile < env (`OWLER_MODELS`, `OWLER_LLM_MODEL`, `OWLER_LLM_JSON`) < `owler init` flags. Default S1 extractor and discoverer: the `haiku_agent` engine (kind `agent`, decision 75): Claude Code subagents answer the prompts of `owler agent prompts`, `owler agent answers` loads them (skill `.claude/skills/owler-agent-extract`); Nemotron and Qwen stay as local engines
- **`src/owler/store.py`** - read context (config, schema, connection, embedder); every read path takes a `Store` and never loads `mappers.py`
- **`src/owler/engine.py`** - the write path on a `Store`: ingestion, `commit` as named steps (schema, grounding, resolve, gate, support, write)
- **`src/owler/evidence.py`** - quote location and verification against the content-addressed source
- **`src/owler/pipeline.py`** - stateless candidate filters, one rejection reason each
- **`src/owler/s1.py` / `llm.py`** - extraction prompt and model client; answers are cached by hash of (model, prompt, schema, input)
- **`src/owler/evaluate.py`** - precision/recall, categorizer AUC, provenance completeness, CQ coverage against `gold.yaml`
- **`src/owler/mcp_server.py`** - read-only MCP tools (`owler_search`, `owler_entity`, `owler_evidence`, `owler_lineage`, `owler_sparql`, ..., plus `find_<class>` / `get_<class>` generated from the schema)
- **`docs/decisions.md`** - every decision about Owler itself, numbered. **`docs/open-questions.md`** - what is still open. **`docs/environment/`** - the same two files for runtime: inference server, which model fills each role, benchmarks, memory on this machine

## How to Use
```bash
uv sync                                  # .env holds OWLER_LLM_KEY, OWLER_DOMAIN, OWLER_HOME (see .env.example)
uv run owler doctor                      # schema, DuckDB, key, model server, embeddings, chat, categorizer
uv run owler demo                        # fresh store from examples/software-gold50 in .owler/demo
uv run owler demo --offline              # no servers: hash embeddings + recorded S1 answers
uv run pytest -q                         # offline tests
uv run owler --json smoke                # hermetic end-to-end with thresholds (exit 2 if one fails)
uv run owler --home .owler/demo eval     # quality metrics against gold.yaml
```
Exit codes: 0 ok, 1 error, 2 check failed, 3 dependency missing. Full command list in `README.md`.

## Rules for agents working here
- **Decisions are delegated.** Pick, then record a numbered entry in `docs/decisions.md`, or in `docs/environment/decisions.md` when it only holds for one machine or model build (server, model choice, thresholds for a build, benchmarks). Numbers are shared across both files; a decision with a product part and a runtime part is split under one number. Reversing one needs a new entry. Report measured results honestly: the fixture sample is small, so say so next to any metric.
- **Changelog and versions.** A commit that closes a decision adds its user-facing line, with the decision number, under `## [Unreleased]` in `CHANGELOG.md`. Breaking a public contract (`docs/versioning.md`: CLI, `--json`, exit codes, MCP, domain files, models profile, store format, snapshots, cache keys) bumps the minor version while 0.x and says **Breaking:** with what to do. A store-format change needs a migration in `db.py`. The version is written only in `src/owler/__init__.py`.
- **Secrets.** `OWLER_LLM_KEY` comes from `.env` (gitignored) only. Never write it to a file, log, test, commit or error message.
- **One DuckDB writer.** Stop `owler mcp` (or any other writer) before `ingest`/`demo`. Use a separate `--home /tmp/...` for experiments; do not write to someone else's `.owler/demo` while it is in use.
- **One heavy model job at a time.** Benchmarks and live runs share oMLX and 36 GB of unified memory. Do not run live S1 calls or a second benchmark while one is running; it skews timings and can swap. Offline work (`--offline`, `pytest`, docs, gold labelling) is always safe.
- **Shared environment.** Do not run `uv sync` / `uv add` or edit `pyproject.toml` while another session is running tests or benchmarks.
- **Gold data.** Add labelled facts to `examples/software-gold50/` and run its `check_gold.py` (verbatim quotes, S0 recall, oracle run) before trusting a metric change.
- **Caches must match the prompt.** `s1_cache.jsonl` is tracked on purpose: it is what makes `pytest` and `smoke` offline and deterministic. The prompt embeds a schema card (class descriptions, key patterns, S1 predicates), so any `schema.yaml` edit there, a prompt change or a model change makes the tests fail with `CacheMiss`. Then re-record `examples/<domain>/s1_cache.jsonl`: with the Haiku agent, `owler agent prompts` on the ADRs, subagents answer, `owler agent answers`, ingest the golden sources into a fresh store, then `owler cache export` and `write_recorded_profile` (decision 75); with a local model, `OWLER_LLM_MODEL=<m> owler demo --live` then `cache export`. Never hand-write cache entries.
- **The gate protects precision, not recall.** Do not loosen quote grounding or the modality filter to raise recall; add gold data and improve extraction instead.
- **Mappers run unsandboxed.** Review generated `mappers.py` before ingesting.
- **Parallel sessions.** When two sessions share the repo, split by files: one owns `src/owler/` + `profiles/` + `docs/decisions.md`; the other works in new files/directories, or in a git worktree.

## Wiki Reference
- Full details: [[personal-owler]]
