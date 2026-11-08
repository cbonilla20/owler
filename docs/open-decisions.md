# Owler: open architecture and tech-stack decisions

Status: partly resolved by `decisions.md` (D-0, D-1, D-2, D-3 decided there). Remaining items are still open.

Constraints: M4 Max, 36 GB unified memory, macOS, no CUDA, offline, solo.

## Corrections to the first draft

- **Ollama is out.** The first draft assumed Ollama. The machine already runs **oMLX** (`~/.omlx/bin/omlx`: "production-ready LLM server for Apple Silicon", commands `start/stop/serve/launch/diagnose/cluster`, multi-model, OpenAI-compatible) and `mlx_lm.server` is installed under Homebrew. Runtime options below are built on these.
- Things I have not verified about oMLX: its structured-output / grammar support, KV-cache reuse, model load/unload policy, embedding support, and VLM support. These need a short check before any runtime decision (see D-1).

## Decisions to discuss

### D-1 Inference runtime (S1 extraction, embeddings, arbitration)
Options: (a) oMLX server over HTTP (already running); (b) `mlx-lm` in-process; (c) `mlx_lm.server`; (d) `llama-cpp-python` with Metal.
Questions to settle with a test, not opinion:
- Does the runtime enforce a JSON schema or grammar at decode time, and how reliably? (The critique claimed other engines lag here; I have not tested that for oMLX.)
- Can it hold an extraction model and an embedding model resident together and load a larger arbitration model on demand without swapping?
- Does it expose logprobs (useful for ranking, not as probability)?
Experiment (<= 1 day): same 50 gold issues, same schema, each runtime; record valid-JSON rate, P/R, docs/min, peak memory.

### D-2 Graph engine for SPARQL and SHACL
Options: `rdflib` (pure Python), `pyoxigraph` (Rust binding, in-process), or no RDF engine at all (SQL only, shapes as Python checks).
Assessment of the critique: it is right that `pyoxigraph` runs in-process, so my "second daemon" objection was wrong; it is still a second store to keep in sync with the record, which is the part of my objection that stands. Its claim that `rdflib` degrades badly beyond ~100k quads is plausible but unmeasured. A real constraint: `pySHACL` works on `rdflib` graphs, so choosing `pyoxigraph` may require converting the delta to `rdflib` for validation, or another SHACL path. Check this first.
Experiment: 500k synthetic quads, 10 CQs, p95 latency and RSS for each; time one delta SHACL validation.

### D-3 System of record and vectors
Candidate: SQLite (WAL) plus `sqlite-vec`. Alternatives: DuckDB, LanceDB, Postgres+pgvector. Keep in mind the single-record rule from D5 in `adjudication.md`. Open: embedding model and dimension; whether vectors justify an index at the expected scale (a few thousand to ~100k items) or brute force suffices.

### D-4 Typicality estimator (S1 prototype)
Options: centroid+radius, k-NN density, soft-margin SVDD.
Critique: single-radius hyperspheres suffer from anisotropy and give false positives on terse items. Reasonable concern; k-NN density is also the simpler fix because it needs no fit. Not settled until measured on the gold issues (accuracy and outlier false-positive rate).

### D-5 Delta definition for the gate
Principle is decided (validate the delta). Open: how to compute the neighbourhood (1-hop? shape-driven?), how to run shapes against it, and whether cross-entity constraints (uniqueness, cardinality) need a fallback global check on a schedule.

### D-6 Parsers and media
Markdown/ADR: a markdown parser with header slugs as anchors. Code anchors: tree-sitter vs none (code-level analysis is out of scope). PDFs/OCR: Docling vs alternatives. Audio: whisper.cpp vs `mlx-whisper`. VLM captions: a VLM served by the same runtime if supported. Chosen after D-1.

### D-7 Agent and user interfaces
CLI (Typer or similar), Datasette for browsing, MCP server over stdio. Decide after Phase 1 whether Datasette is worth the dependency.

### D-8 Process model, backup, offline check
Single Python package with embedded stores plus the model server. Backup = SQLite `.backup` + content-addressed sources + exported JSONL/N-Quads. Offline check disables the network and runs the smoke test.

### D-9 Memory budget
The critique's table puts a 7B extractor (~5.5 GB), embedder (~1.2 GB), a 32B arbitrator (~20 GB), stores and OS at ~32 GB of 36, and says "zero swap thrashing". That is an estimate, not a measurement: KV cache grows with context, MLX allocations differ from GGUF, and the stores use more than the table lists. Treat 32B arbitration as on-demand only and measure peak RSS in Phase 0. A 14B-class arbitrator is the fallback.

### D-10 Schedule
25 days (my first plan) vs 32 days (critique, media split out). The difference is mostly media and hardening. Decide after Phase 0 gives real throughput numbers.

## Assessment of the critique in one table

| Critique point | Status |
|---|---|
| Validate delta, not whole graph | Accepted (design rule) |
| Anchor locators to revision + stable anchor | Accepted (design rule) |
| Drop Ollama for an MLX-based runtime | Accepted; specific runtime is D-1 |
| Use `pyoxigraph` instead of `rdflib` | Plausible; open, D-2 (SHACL compatibility unverified) |
| Replace centroid+radius with k-NN/SVDD | Plausible; open, D-4 |
| Memory table "zero swap thrashing" | Unmeasured; D-9 |
| 32-day schedule | Plausible; D-10 |
| SQL schema sketch | Close to the data model in `adjudication.md`; `s1_confidence` should be `s1_rank` (ranking only) and `evidence.file_path` belongs on `source` |

---

## Discussion log, 2026-11-08 (user feedback; proposed resolutions, still open until Phase 0 data)

### D-0 Implementation language: DECIDED 2026-11-08 (Python first)
Proposal: all-Python for the MVP, behind narrow interfaces (`Protocol` + golden tests) so a stage can move to Rust via PyO3/maturin if a Phase 1 profile shows it over budget. Likely candidates: S0 parsing of large git histories, neighbourhood extraction for the gate, locator re-verification. Reasons: the key dependencies are Python-first (`mlx-lm`, `pySHACL`, `rdflib`, Docling); performance-critical dependencies are already native (`sqlite-vec`, `pyoxigraph`, `tree-sitter`); Python gives agents a faster feedback loop. A Rust SHACL implementation (`rudof`) may exist; maturity unchecked.

### Agentic-friendly design (new design rule, proposed)
- Built with agents: typed interfaces, small modules, deterministic tests, record/replay S1 fixtures, one-command smoke test, project `CLAUDE.md`.
- Used by agents: every CLI command has `--json`, stable exit codes, idempotent behaviour, structured errors; MCP tools in Phase 3.

### D-2 resolved (proposed)
`rdflib` is the single derived semantic view over SQLite. Delta gate runs on an ephemeral in-memory graph with a cached, pre-parsed shapes graph. Swap the query read-path to `pyoxigraph` only if the 25 CQs exceed p95 500 ms on 100k+ quads. Caveats: "<1 ms per validation" is unmeasured (shape parsing and per-call setup); "FFI overhead erases the gain" is unmeasured.

### D-4 experiment refined
Use cross-validation over all 50 labelled issues (a 15-item test split cannot support an 80% claim). Compare centroid with max radius, centroid with percentile radius, and k=3 NN. Score both top-1 classification and outlier detection (false positives on terse-but-valid items).

### D-9 conceded
Never hold the extractor and a 32B arbitrator resident together. Default arbitrator: ~14B 4-bit, or a sequential lifecycle (stop extractor, load 32B, run batch, unload). The ~15 GB sum omits KV cache, VLM, whisper and Docling; record peak memory under load in Phase 0.

### D-10 gate rule (proposed)
Phase 0 (3 days, hard stop): 20 real issues + 2 ADRs through the local model; measure tokens/s, schema-error rate, peak memory. Add a half-day install-and-run check of Docling and whisper, because the schedule variance comes from media dependencies and git edge cases, not extraction latency. If extraction exceeds ~5 s per chunk or the media check fails, lock 32 days and move audio/diagram ingestion to post-MVP; otherwise keep 25.

---

## Discussion log, 2026-11-08 (part 2)

### Agentic access: DECIDED (core requirement)
Humans and agents reach the ontology through the same surface: an MCP server plus a CLI/harness. There is no separate "human path" in the core. Every capability is a tool with a typed input/output schema, `--json` output on the CLI, stable exit codes, idempotent commands, structured errors, and citations in every answer. The review queue, schema-proposal accept/reject, and the smoke test are tools too. A UI (Datasette or other) is a client of that surface, not a parallel path.

### D-11 Distribution-readiness (new). Target: solo now, distributed later
Decision: do not build distribution now; avoid choices that block it. Cheap rules to adopt in Phase 0-1:
1. Storage behind a repository interface. SQLite is the first implementation; a Postgres (+ pgvector) implementation must be possible without touching callers. Both reference systems below use Postgres/pgvector or a managed graph; SQLite is single-writer.
2. Globally unique, time-sortable IDs (UUIDv7/ULID) for assertions, sources, runs and proposals. No autoincrement keys in the shared model (the earlier SQL sketch used one for `evidence`).
3. Append-only assertion log plus content-addressed sources. Derived views are rebuildable; this makes replication and merge tractable.
4. `namespace` on every assertion/source/proposal from day one (AWS isolates by namespace with role-based access). Single namespace now.
5. Deterministic, idempotent ingest keyed by `(source revision, extractor version, prompt hash)`, so work can later be queued across workers.
6. Model access via an OpenAI-compatible endpoint only. oMLX serves that API, and both reference systems accept OpenAI-compatible endpoints, so local-to-remote becomes a config change.
7. MCP: stdio first, with the tool layer written so streamable-HTTP transport can be added later.
8. Authorization hook points (who may accept a schema proposal, who may read a namespace) exist as a function call even if it always returns "allow" in the MVP. AWS uses Cedar policies for this (`cedar-policy-authoring.md`); not evaluated.
Not now: queues, workers, consensus, sharding, multi-writer merge.

### D-12 Library candidates by role (not only models)
All Python unless noted. These are candidates, nothing here has been installed or checked for Apple Silicon or for oMLX compatibility.

| Role | Candidates | Notes |
|---|---|---|
| Schema as single source of truth | LinkML; Pydantic | LinkML can generate JSON Schema, SHACL, OWL; Pydantic gives typed tool I/O. Check how well LinkML SHACL output works with pySHACL |
| RDF, validation, inference | rdflib, pySHACL, owlrl; owlready2 | AWS uses owlready2 (LGPL-3.0, license matters). Decision D-2 stands |
| Constrained / structured LLM output | Outlines, llguidance or xgrammar, Instructor | Depends on D-1; may be handled by the server |
| Prompt/eval optimization against gold | DSPy; promptfoo / Inspect AI | Optional; only after the gold set exists |
| Record/replay of S1 calls | vcrpy / pytest-recording; syrupy (snapshots); hypothesis (property tests on the gate) | Directly supports the agentic-development rule and the smoke test |
| Tabular S0 | DuckDB, Polars; Morph-KGC or hand-written mapper for R2RML | DuckDB can read JSON/CSV/Parquet and attach SQLite |
| Git / code mining | PyDriller, pygit2 or dulwich; tree-sitter | PyDriller targets repo mining; check it handles the volume |
| Documents / media | markdown-it-py, Docling, mlx-whisper or whisper.cpp | See D-6 |
| Entity resolution | rapidfuzz; Splink (probabilistic record linkage) | rapidfuzz for the MVP; Splink if duplicates grow |
| Ontology alignment | OntoAligner | Cited by the council; unverified |
| Clustering for drift | scikit-learn, hdbscan | Slow-path schema-drift detection |
| Vectors / rerank | sqlite-vec; FAISS or usearch; sentence-transformers rerankers | sqlite-vec first |
| Serving | official MCP Python SDK or FastMCP; FastAPI; Typer; Datasette | FastMCP is what Auto Ontology uses |
| Tooling | uv, ruff, mypy or pyright, pytest | AWS uses uv, ruff, mypy, pytest |
| Later, distributed | Postgres + pgvector; a queue (Dramatiq, Celery, Temporal); OpenTelemetry | Defer; keep behind the D-11 interfaces |

for more discussions and questions go here
pre-development-questions.md