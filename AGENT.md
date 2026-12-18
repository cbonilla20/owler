# owler

## Purpose
An ontology engine and harness that pairs a coding agent with a deterministic engine to turn raw project artifacts into an evidence-grounded knowledge graph—without semantic drift. The agent drafts the schema and mappers; the engine ingests, validates, and stores the facts. Developers and AI agents query the graph via CLI or MCP, with every answer anchored to a verifiable, verbatim quote.

## Architecture
Two extraction stages feed one gate and one store:
1. **Sources** - files (binary ones rendered to text by `media.py`), databases (`ingest-db`, connections profile), code at a pinned commit (`ingest-git`, `format: code`); stored by SHA-256, chunked, each run records the source's origin (for `drift`)
2. **S0** (deterministic, no model) - `<domain>/mappers.py`, table maps (`map:` on csv/json/yaml/sql sources), and parsers switched on per source: `blocks` (Mermaid, folder trees), `changelog`, `steps` (numbered procedures), `glossary`, `ossie` (Apache Ossie model files). `authored: true` sources are curated truth and win over extraction on one-value predicates
3. **S1 extraction** (the `s1_extractor` role: Haiku through the agent harness by default, or any chat endpoint) - facts from prose, each labelled with `modality`; only `factual` continues. `s1:` lists the predicates per source, or several passes (`[[a, b], [c]]`); `sections: true` adds the heading path as context. An optional **categorizer** (Decision-2.0-Sol-2B) scores support and triage
4. **Write path** (`engine.commit`) - schema check -> filter chain (`pipeline.py`: modality, self loop, quote grounding, co-listed names, definition shape) -> entity resolution (key, alias, embedding) -> **S2 gate** (structural + SHACL on the 1-hop delta, including `cardinality` and `functional`) -> support check. Refusals go to the proposals queue
5. **Store** - one DuckDB file (store format 3) plus content-addressed sources; Parquet snapshots; an `rdflib` view for SPARQL. Upkeep: `review`, `consolidate` (same-name entities across classes), `drift` (sources changed since ingest), `check-graph`, `verify`
6. **Reads** - CLI (`--json`) and read-only MCP with the same answers: search, entity (filters, depth), `path`, lineage, SPARQL, `locate`, context `pack`; `owler mcp --visibility/--profile` serves an **audience view** (a separate in-memory DuckDB holding only visible rows)

The engine is domain-agnostic. A domain is a directory: `schema.yaml` (single source of truth; SHACL is compiled from it), `mappers.py` when a source needs code, optional `cqs.yaml`, `questions.yaml`, `gold.yaml`, `shapes_extra.ttl`. A schema `extends:` Owler's packs in `src/owler/schemas/`: `core` (always), `operations`, `glossary`, `locations`, `semantic_layer`, `changelog`; the domain's own definitions win, a redefined pack verb keeps the pack's domain and range too, and `Thing` as a domain or range means any class. Predicates may carry `inverse`, `cardinality`, `reason`, `visibility` and `profiles`. **`examples/software-gold50/` is the reference domain for demo, smoke, tests and evaluation** (54 issues, 20 ADRs, 63 S1 / 324 S0 gold facts, negatives, 25 CQs). Tests share one golden store built from it (`tests/conftest.py`). Domain precedence: `--domain` > domain saved by `owler init` > `OWLER_DOMAIN` > `examples/software-gold50`.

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
- **`src/owler/schema.py`** + **`schemas/*.yaml`** - schema loading, pack merging (`extends`), verb metadata, SHACL compilation, the S1 schema card
- **Source parsers** - `media.py` (PDF, Excel, Word, PowerPoint, HTML, email, subtitles, OCR, audio as text renditions; routing by file type; decision 111), `tables.py` (`map:`), `connections.py` (databases, object stores), `blobs.py` (files in S3/MinIO buckets; decision 112), `blocks.py`, `changelog.py`, `steps.py`, `glossary.py`, `ossie.py` (Ossie files as sources and `map draft --from`), `sources.py` (storage, chunking, `git_files` for code)
- **`src/owler/harness.py` / `agent.py`** - the agent engine: batches of uncached prompts to a headless coding agent, every answer validated before it enters the cache
- **Upkeep** - `review.py` (accept, correct, relabel, merge), `consolidate.py` + `sameness.py` (spelling, cross-class and refinement merges; merge proposals by name rules, the categorizer only for open pairs), `drift.py` (sources vs their current state), `contradictions.py`
- **Reads and views** - `query.py`, `graph.py` (`path`, neighbourhoods), `locations.py` (`locate`), `pack.py` (context pack under a token budget), `audience.py` (visibility views), `questions.py` (agent question battery), `dashboard.py`
- **Workspace** (`src/owler/workspace.py`, decision 108) - one ontology per folder under `~/.owler/` (`OWLER_WORKSPACE`), picked with `-w NAME`; store precedence `--home` > `-w` > `OWLER_HOME` > `~/.owler/default`. `owler mcp` without a store serves all of them (`owler_ontologies`, an `ontology` argument on every tool)
- **`src/owler/mcp_server.py`** - read-only MCP tools (`owler_search`, `owler_entity`, `owler_path`, `owler_evidence`, `owler_lineage`, `owler_sparql`, `owler_locate`, `owler_drift`, ..., plus `find_<class>` / `get_<class>` generated from the schema, and the `owler://<domain>/<visibility>` pack resource)
- **`docs/decisions.md`** - every decision about Owler itself, numbered. **`docs/open-questions.md`** - what is still open. **`docs/environment/`** - the same two files for runtime: inference server, which model fills each role, benchmarks, memory on this machine

## How to Use
```bash
uv sync                                  # .env holds OWLER_LLM_KEY (see .env.example); stores live in ~/.owler/<name>
uv run owler doctor                      # schema, DuckDB, key, model server, embeddings, chat, categorizer
uv run owler demo                        # fresh store from examples/software-gold50 in ~/.owler/demo
uv run owler demo --offline              # no servers: hash embeddings + recorded S1 answers
uv run pytest -q                         # offline tests
uv run owler --json smoke                # hermetic end-to-end with thresholds (exit 2 if one fails)
uv run owler -w demo eval                # quality metrics against gold.yaml
uv run owler workspace list              # every ontology in ~/.owler (OWLER_WORKSPACE), with state and size
```
Exit codes: 0 ok, 1 error, 2 check failed, 3 dependency missing. Full command list in `README.md`.

## Rules for agents working here
- **Decisions are delegated.** Pick, then record a numbered entry in `docs/decisions.md`, or in `docs/environment/decisions.md` when it only holds for one machine or model build (server, model choice, thresholds for a build, benchmarks). Numbers are shared across both files; a decision with a product part and a runtime part is split under one number. Reversing one needs a new entry. Report measured results honestly: the fixture sample is small, so say so next to any metric.
- **Changelog and versions.** A commit that closes a decision adds its user-facing line, with the decision number, under `## [Unreleased]` in `CHANGELOG.md`. Breaking a public contract (`docs/versioning.md`: CLI, `--json`, exit codes, MCP, domain files, models profile, store format, snapshots, cache keys) bumps the minor version while 0.x and says **Breaking:** with what to do. A store-format change needs a migration in `db.py`. The version is written only in `src/owler/__init__.py`.
- **Secrets.** `OWLER_LLM_KEY` comes from `.env` (gitignored) only. Never write it to a file, log, test, commit or error message.
- **One DuckDB writer.** Stop `owler mcp` (or any other writer) before `ingest`/`demo`. Use a separate `--home /tmp/...` for experiments; do not write to an ontology another session is using (`owler workspace list` shows `locked`). A workspace MCP server (`owler mcp`) opens stores per call and does not block writers.
- **One heavy model job at a time.** Benchmarks and live runs share oMLX and 36 GB of unified memory. Do not run live S1 calls or a second benchmark while one is running; it skews timings and can swap. Offline work (`--offline`, `pytest`, docs, gold labelling) is always safe.
- **Shared environment.** Do not run `uv sync` / `uv add` or edit `pyproject.toml` while another session is running tests or benchmarks.
- **Gold data.** Add labelled facts to `examples/software-gold50/` and run its `check_gold.py` (verbatim quotes, S0 recall, oracle run) before trusting a metric change.
- **Caches must match the prompt.** `s1_cache.jsonl` is tracked on purpose: it is what makes `pytest` and `smoke` offline and deterministic. The prompt embeds a schema card (class descriptions, key patterns, S1 predicates), so any `schema.yaml` edit there, a prompt change or a model change makes the tests fail with `CacheMiss`. Then re-record `examples/<domain>/s1_cache.jsonl`: with the Haiku agent, `owler agent prompts` on the ADRs, subagents answer, `owler agent answers`, ingest the golden sources into a fresh store, then `owler cache export` and `write_recorded_profile` (decision 75); with a local model, `OWLER_LLM_MODEL=<m> owler demo --live` then `cache export`. Never hand-write cache entries.
- **The gate protects precision, not recall.** Do not loosen quote grounding or the modality filter to raise recall; add gold data and improve extraction instead.
- **Mappers run unsandboxed.** Review generated `mappers.py` before ingesting.
- **Parallel sessions.** When two sessions share the repo, split by files: one owns `src/owler/` + `profiles/` + `docs/decisions.md`; the other works in new files/directories, or in a git worktree.

## Wiki Reference
- Full details: [[personal-owler]]
