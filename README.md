<p align="center"><img src="assets/brand/owler-logo.svg" width="140" alt="Owler logo: an owl head made of graph nodes"></p>

# Owler

An ontology engine and harness that pairs a coding agent with a deterministic engine to turn raw project artifacts into an evidence-grounded knowledge graph—without semantic drift. The agent drafts the schema and mappers; the engine ingests, validates, and stores the facts. Developers and AI agents query the graph via CLI or MCP, with every answer anchored to a verifiable, verbatim quote.

It is built from four layers: the **harness** (CLI, MCP, review loop, `doctor`, `models.yaml`), the **engine** (S0 mappers, S1 extraction, filter chain, gate, DuckDB store), a **domain** (`schema.yaml` + `mappers.py`), and **test assets** (`examples/software-gold50`, the golden dataset used to measure all of it).

```
S0 mappers (deterministic) ─┐
S1 LLM extraction (oMLX) ───┼─► alignment ─► S2 gate (structural + SHACL on the delta) ─► DuckDB file  ─► Parquet snapshots
S1 categorizer (Decision-2.0)┘                                                              ├─ CLI / MCP (read-only)
                                                                                            └─ rdflib SPARQL view
```

Decisions: `docs/decisions.md`. Open items: `docs/open-questions.md`. Doc index: `docs/README.md`. Council adjudication: `docs/adjudication.md`.

## Setup (already done on this machine)

```bash
uv sync                      # includes torch + transformers for the Decision-2.0-Sol-2B categorizer
uv tool install --editable . # optional: a global `owler` command that works from any folder
```

oMLX must serve `NVIDIA-Nemotron-3.5-Bolt-E4B-MLX-oQ4e` (the S1 generator; set `OWLER_LLM_MODEL` to use another, e.g. `LFM3-Omni-2B`) and `embeddinggemma-2` at `http://localhost:8999/v1`. No flags are needed from the repo root.

### Using `owler` from any folder

The CLI does not depend on this checkout or on the folder you run it in (decision 42). `owler --json doctor` prints which files it used.

| Setting | Comes from (first match wins) |
|---|---|
| Store (`--home`) | `--home`, `OWLER_HOME` in the environment or in `./.env` of the folder you are in, else `./.owler` |
| Domain (`--domain`) | `--domain`, the domain saved by `owler init` (absolute path), `OWLER_DOMAIN` (environment or `./.env`), else this checkout's `examples/software-gold50` |
| Model key, model settings | the environment, `./.env`, `~/.config/owler/.env`, this checkout's `.env` |
| `models.yaml` | `OWLER_MODELS`, `~/.config/owler/models.yaml`, this checkout's `models.yaml` (never the current folder) |

Only `OWLER_*` keys are read from any `.env`, so running Owler inside another project never loads that project's secrets. `OWLER_HOME` and `OWLER_DOMAIN` are taken only from the current folder's `.env`, never from the user or checkout one. `OWLER_CONFIG_DIR` (or `$XDG_CONFIG_HOME/owler`) moves the user config folder.

```bash
cd ~/some-project
owler init --domain ~/domains/software     # store in ./.owler, domain saved as an absolute path
owler ingest docs --kind doc --glob '*.md' --report report.md   # what was accepted, refused and why
owler report --source ARCHITECTURE        # the same report later, for the whole store or some files
```

### New material: discover, review, then extract strictly

1. `owler ingest docs --kind doc --discover --report report.md` on a scratch store. The extractor may answer
   `other` (with a relation) or class `Other` (with a kind) when nothing in the schema fits. Those candidates are
   checked (quote in the text, factual) and always go to review as `schema_gap`; nothing new enters the store.
2. Read **Possible schema additions** in the report: relations and kinds grouped by frequency, each with quotes.
3. Add what is worth keeping to `schema.yaml`. Start from the shipped core with `extends: [core]` (`Component`,
   `Concept`, `partOf`, `dependsOn`, `informs`) and list per source the predicates its prose can state
   (`sources.<kind>.s1: [partOf, dependsOn]`), so the extractor's prompt stays small.
4. Re-ingest without `--discover`, or keep the refused candidates with `owler review correct`.

## Test it

```bash
uv run owler doctor                # checks schema, DuckDB, key, model server, embeddings, chat, categorizer
uv run owler demo                  # fresh store from examples/software-gold50 (the default dataset) and what it knows
uv run owler demo --offline        # same, no servers: hash embeddings + recorded model answers
uv run pytest                      # offline end-to-end tests on examples/software-gold50
uv run owler --json smoke          # hermetic end-to-end with thresholds (exit 2 if one fails)

# then explore the store the demo built
H=.owler/demo
uv run owler --home $H entity ADR-7              # cited assertions
uv run owler --home $H search "which storage did we choose"
uv run owler --home $H sparql 'SELECT ?k WHERE { ?d a o:Decision ; o:status "accepted" ; o:key ?k }'
uv run owler --home $H sql "select predicate, origin, count(*) from assertion group by all"
uv run owler --home $H evidence <assertion_id>   # re-verified against the stored source
uv run owler --home $H cq                        # competency questions
uv run owler --home $H eval                      # precision/recall, categorizer AUC, provenance
uv run owler --home $H proposals                 # quarantined candidates (what the gate refused, and why)
uv run owler --home $H export --format parquet --out /tmp/snap     # portable snapshot incl. raw sources
uv run owler --home /tmp/new init --domain examples/software-gold50 && uv run owler --home /tmp/new import-parquet /tmp/snap

# ingest your own data (stop `owler mcp` first: DuckDB allows one writer)
uv run owler --home .owler ingest path/to/file.json --kind github_issues
uv run owler --home .owler ingest-git .
```

MCP (Claude Code): `.mcp.json` is committed; build the store with `uv run owler demo --offline` and start Claude Code from this
directory. Tools, test prompts and troubleshooting: `docs/mcp-testing.md`.

Exit codes: 0 ok, 1 error, 2 check failed (cq/verify/eval/smoke), 3 dependency missing.

## Your own domain

A domain is a directory: `schema.yaml` (classes, predicates, source kinds), `mappers.py` (S0 functions
`def f(rec: Record) -> list[Candidate]`), optional `cqs.yaml`, `gold.yaml`, `shapes_extra.ttl`. `owler inspect <dir>`
profiles data for an agent drafting these. Mapper code is executed without a sandbox: review it.

## Measured on software-gold50 (live models, 2026-11-08)

Nemotron-3.5-Bolt-E4B (S1) + embeddinggemma-2 + Decision-2.0-Sol-2B on MPS; about 5 min for the whole dataset.
Re-recorded after the key-policy schema change (decision 34). The
offline replay (`s1_cache.jsonl`, hashing embeddings) reproduces the same numbers.

| Metric | Value | Note |
|---|---|---|
| Provenance completeness | 1.00 | every accepted assertion re-verifies against its source |
| S0 recall | 1.00 | 324 gold facts; 0/9 S0 negatives emitted |
| S1 precision / recall | 0.948 / 0.873 | 55 of 63 gold facts; `supersedes` 5/5, `affects` 27/31, `dependsOn` 23/27 (ADR prompt scoped to its 3 predicates, decision 46) |
| S1 negatives accepted | 0 / 20 | negated, counterfactual, hypothetical and decoy statements |
| Categorizer AUC (supported vs not) | 0.892 | 61 vs 14 judged candidates: few negatives, read with care |
| Triage accuracy / coverage | 0.944 / 0.667 | 36 of 54 issues answered; the rest go to review as low confidence |
| Competency questions | 21 / 25 | failed: cq18, cq20, cq24, cq25 (missing `dependsOn`/`affects` facts) |

One annotator, one run per model. Floors in `gold.yaml` are regression guards, not quality claims.

## Known limitations
- Input limits (`config.json` or `owler init` flags): `s1_max_chars` (3500) per S1 call, `s1_overflow` = `window`
  (default: long chunks go in overlapping windows, nothing dropped) or `truncate`; `triage_max_chars` (2000, head only).
  Every cut is counted in the ingest stats (`s1_truncated_*`, `s1_windows_extra`, `triage_truncated*`) and warned on stderr.
- S1 recall is low with a 2B generator; the gate protects precision, not recall.
- The quote chosen by S1 can be a nearby sentence that does not itself state the fact; the categorizer checks the
  fact against the whole chunk plus document title. Evidence-sentence selection is not verified.
- Categorizer: CPU/float32 with reference kernels, ~2-3 s per chunk. Probabilities are uncalibrated (ranking only).
- Hash embedder is a test fallback only; real runs use `embeddinggemma-2`.
- DuckDB is single-writer: while `owler mcp` is running, ingestion is refused with a clear message (stop the server first).
- Entity/text search is brute force (cosine over all entity embeddings, keyword match over chunks): fine for thousands of rows, not millions. DuckDB `vss` (HNSW) and `fts` (BM25) are the upgrade path; both are extensions that download once.
- No audio/image ingestion, no distributed mode, no reasoning beyond SHACL/SPARQL.

## Choosing models (`models.yaml`)

Tasks ask for a role; `models.yaml` says which engine serves it. To try another generator change one line under `roles`
(for example `s1_extractor: qwen`), or set `OWLER_LLM_MODEL=<name>` for one run. Roles: `s1_extractor`, `embedder`,
`categorizer`. `owler doctor` prints what each role resolves to and fails if an endpoint is not on this machine.
A replay of recorded answers only works for the model that was recorded (see `docs/decisions.md`, decision 25).

## Reviewing proposals

```
uv run owler review list                      # pending items (quarantined facts, merges, schema suggestions)
uv run owler review show <id>                 # with the quote and its surrounding text
uv run owler review accept <id> --note "why"  # facts are re-checked against the source and the shapes
uv run owler review reject <id> --note "why"
uv run owler review reject-all --kind quarantine --reason low_support --note "categorizer was right"
```
Agents get the same through MCP when started with `owler mcp --allow-review` (read-only otherwise).
