<p align="center"><img src="assets/brand/owler-logo.svg" width="140" alt="Owler logo: an owl head made of graph nodes"></p>

# Owler

An ontology engine and harness that pairs a coding agent with a deterministic engine to turn raw project artifacts into an evidence-grounded knowledge graph—without semantic drift. The agent drafts the schema and mappers; the engine ingests, validates, and stores the facts. Developers and AI agents query the graph via CLI or MCP, with every answer anchored to a verifiable, verbatim quote.

It is built from four layers: the **harness** (CLI, MCP, review loop, `doctor`, models profiles), the **engine** (S0 mappers, S1 extraction, filter chain, gate, DuckDB store), a **domain** (`schema.yaml` + `mappers.py`), and **test assets** (`examples/software-gold50`, the golden dataset used to measure all of it).

![Owler architecture: sources, S0 rules and table maps, the S1 extractor, pre-checks, entity matching, the S2 gate, the optional support check, the fact store and the query tools; refused candidates go to the proposals queue](docs/explainer/diagrams/architecture.svg)

A fact enters only through the main row; anything refused waits in the proposals queue with its reason. The full technical explainer (an interactive page with every diagram) is `docs/explainer/owler.html`.

Decisions: `docs/decisions.md`. Open items: `docs/open-questions.md`. Runtime and benchmarks (server, models, memory): `docs/environment/`. Next steps and scenarios: `docs/roadmap.md`. Doc index: `docs/README.md`. Council adjudication: `docs/adjudication.md`.

## Install

**Requirements:** Python 3.12+ and [uv](https://docs.astral.sh/uv/). Tested on an Apple M4 Max (macOS); CI runs
the offline tests on Linux.

The repository is private for now: you need read access to `cbonilla20/owler` (ask the owner), or the wheel file
the owner sends you.

```bash
uv tool install git+ssh://git@github.com/cbonilla20/owler.git@v0.6.0   # or: uv tool install owler-0.6.0-py3-none-any.whl
owler --version
owler smoke                           # offline, no model: the bundled golden domain, recorded answers, all checks
owler demo --offline                  # builds ~/.owler/demo from the bundled example and shows what it knows
```

`smoke` and `demo --offline` need nothing else. To extract facts from **your own** documents, Owler needs a model
for the S1 extractor role, chosen in a **models profile** (decision 52). Pick one:

| Profile (`owler profile install NAME`) | You also need | Notes |
|---|---|---|
| `claude-agent` (simplest) | [Claude Code](https://claude.com/claude-code) logged in (`claude` on your `PATH`) | `owler ingest` calls `claude -p` on Haiku, one call per batch of 15 prompts (decision 78). About $0.03 for the 20 golden ADRs. **Your documents go to Anthropic**: decide that per project. No categorizer |
| `openai-compatible` | Any OpenAI-compatible server (Ollama, LM Studio, vLLM, llama.cpp, a hosted API); edit the copied file | Fill in the URL, model names and `api_key_env` |
| `m4-omlx` | Apple Silicon, local model servers | The profile Owler is tested with: Haiku extracts, local models embed, the optional categorizer checks |

```bash
owler profile list                    # what ships, and where `install` writes (~/.config/owler/models.yaml)
owler profile install claude-agent
owler doctor                          # what each role resolves to; probes every server
```

From a checkout (development):

```bash
uv sync                               # core only: no torch, no mlx
uv run owler profile install m4-omlx  # or edit profiles/*.yaml and point OWLER_MODELS at it
uv run owler doctor
git config core.hooksPath scripts/hooks   # ruff + offline tests before each commit
```

Without a profile, Owler runs offline: hashing embeddings, no categorizer, and S1 only from recorded answers
(`demo --offline`, `smoke` and the tests still run).

### The categorizer is optional

A second, small model (Decision-2.0, a System One classifier) can check each extracted fact against its text and
triage issues. Without it, facts are still checked by quote, modality and the gate; `eval` lists its metrics as not
measurable. `owler categorizer setup` picks a deployment for the machine it runs on (decisions 82, 104):

| Machine | Backend | Model | Accelerator |
|---|---|---|---|
| macOS, Apple Silicon | `mlx` | `moritalous/Decision-2.0-Sol-2B-MLX-4bit` (4-bit, ~1 GB) | Metal |
| Linux | `torch` | `vllm-sr/Decision-2.0-Sol-2B` (original) | CUDA (NVIDIA); ROCm with `--torch-index`; else CPU |
| Windows | `torch` | `vllm-sr/Decision-2.0-Sol-2B` | CUDA with `--torch-index` (PyPI torch is CPU-only there); else CPU |
| macOS, Intel | `torch` | `vllm-sr/Decision-2.0-Sol-2B` | CPU |
| Anywhere | `--url` | whatever the server runs | a GPU box, container or cluster already serving System One |

```bash
owler categorizer status                                   # what is bound, and what this machine would use
owler categorizer setup --trust-remote-code                # auto: downloads, serves on 127.0.0.1:8000, binds it
owler categorizer setup --backend torch --device cuda --trust-remote-code
owler categorizer setup --url http://gpu-box:8000/v1 --api-key-env OWLER_CAT_KEY   # bind a remote server
owler categorizer stop
```

`setup` does nothing when a categorizer already answers; it keeps a backup of `models.yaml` when it binds one. Each
local server runs in a throwaway uv environment, so Owler's own environment never needs torch or mlx. The model
folder's Python is executed, so it needs `--trust-remote-code`; read it first. The in-process kinds
(`transformers_classifier`, `mlx_classifier`) remain available by hand.

### Using `owler` from any folder

The CLI does not depend on this checkout or on the folder you run it in (decision 42). `owler --json doctor` prints which files it used.

| Setting | Comes from (first match wins) |
|---|---|
| Store (`--home`, `-w`) | `--home DIR`, `-w NAME` (= `~/.owler/NAME`), `OWLER_HOME` in the environment or in `./.env` of the folder you are in, else `~/.owler/default` |
| Domain (`--domain`) | `--domain`, the domain saved by `owler init` (absolute path), `OWLER_DOMAIN` (environment or `./.env`), else the bundled `examples/software-gold50` |
| Model keys | the environment, `./.env`, `~/.config/owler/.env`, this checkout's `.env`; each engine names its variable (`api_key_env`, default `OWLER_LLM_KEY`) |
| Models profile | `OWLER_MODELS`, the ontology's own `models.yaml` (`owler -w NAME profile install P --store`), `~/.config/owler/models.yaml`, this checkout's untracked `models.yaml` (never the current folder); none = offline mode |

Only `OWLER_*` keys are read from any `.env`, so running Owler inside another project never loads that project's secrets. `OWLER_HOME` and `OWLER_DOMAIN` are taken only from the current folder's `.env`, never from the user or checkout one. `OWLER_CONFIG_DIR` (or `$XDG_CONFIG_HOME/owler`) moves the user config folder.

### The workspace

Every ontology is a folder under `~/.owler/` (`OWLER_WORKSPACE` moves it), outside your projects and outside this
checkout, and is named by that folder: `owler -w NAME ...` opens it from any directory (decision 108).

```bash
owler workspace list                               # ontologies, their schema, size and state (locked while ingesting)
owler workspace import old/.owler/store --as sales # copy an existing store and its domain into ~/.owler/sales
owler mcp                                          # serve every ontology: owler_ontologies + an `ontology` argument
owler -w sales mcp                                 # serve one, with find_<class>/get_<class> from its schema
```

```bash
cd ~/some-project
owler -w software init --domain ~/domains/software   # store in ~/.owler/software, domain saved as an absolute path
owler ingest docs --kind doc --glob '*.md' --report report.md   # what was accepted, refused and why
owler report --source ARCHITECTURE        # the same report later, for the whole store or some files
```

### New material: discover, review, then extract strictly

![Onboarding: a discovery run proposes schema additions, a person edits schema.yaml, strict runs follow](docs/explainer/diagrams/onboarding.svg)

1. `owler ingest docs --kind doc --discover --report report.md` on a scratch store. The extractor may answer
   `other` (with a relation) or class `Other` (with a kind) when nothing in the schema fits. Those candidates are
   checked (quote in the text, factual) and always go to review as `schema_gap`; nothing new enters the store.
2. Read **Possible schema additions** in the report: relations and kinds grouped by frequency, each with quotes.
3. Add what is worth keeping to `schema.yaml`. Start from the shipped core with `extends: [core]` (`Component`,
   `Concept`, `partOf`, `dependsOn`, `informs`) and list per source the predicates its prose can state
   (`sources.<kind>.s1: [partOf, dependsOn]`), so the extractor's prompt stays small.
4. Re-ingest without `--discover`, or keep the refused candidates with `owler review correct`.

### Structured parts are parsed, not guessed

Some text has a grammar; a parser reads it exactly and the model never sees it. Per source in `schema.yaml`:

```yaml
extends: [core, changelog]
classes:
  Component:
    merge: {embedding: false}        # optional: never join two names of this class by embedding (decision 55)
sources:
  doc:
    format: markdown
    s1: [dependsOn, partOf]
    blocks:                          # Mermaid flowcharts and folder trees (decision 49); `true` = every arrow dependsOn
      arrows:                        # what an arrow states (decision 57): label, then style, then default
        default: linksTo             # core predicate: "the diagram draws an arrow", meaning not stated
        styles: {dotted: none}       # solid | dotted | thick; none = skip the arrow
        labels:
          reads: dependsOn
          contains: {predicate: partOf, reverse: true}
  changelog:
    format: markdown
    changelog: true                  # Keep a Changelog -> Release, releasedOn, follows, change (decision 56)
```

Define `mentions` (domain `Release`, range your keyed classes, e.g. `[Issue, Decision]`) to link changelog entries
to the issues and decisions they cite.

### Tables and databases: rows to facts, no Python

A tabular source (`format: csv`, `json` or `sql`) is read one row per chunk, and a `map:` says which entities a row
describes (decision 80). Each fact quotes its `"column": value` pair, so it re-verifies like a quote from prose.
For databases, the query lives in `schema.yaml` and the connection in a **connections profile**, like the models
profile (decision 81):

![Tables and databases: connections.yaml and a format: sql source feed ingest-db, which stores a row snapshot; the map turns each row into facts that join the prose](docs/explainer/diagrams/tables.svg)

```yaml
sources:
  ownership:
    format: sql                       # or csv / json for files, with `owler ingest FILE --kind ownership`
    query: SELECT component, team_id, since FROM ownership
    map:
      - class: Component
        label: "{component}"          # key: for classes with a key_pattern, label: for named ones
        valid_from: "{since}"
        facts:
          ownedBy: {class: Team, key: "team/{team_id}"}   # a link; "{column}" alone is a literal
```

```bash
owler connections init                # ~/.config/owler/connections.yaml: sqlite, duckdb, postgres, mysql, s3
owler connections list --check        # probes each one (DSNs come from env vars, never from the file)
owler ingest-db team_db               # every `format: sql` source, read-only; or a .sqlite/.duckdb path
```

Every ingest stores the rows it read as a snapshot, so evidence points at what was read, not at a database that
changed since; the same rows give `unchanged`, new rows a new source. Postgres and MySQL go through DuckDB's
extensions (downloaded on first use); SQLite and DuckDB files need nothing. The golden domain has a team database
(`data/team.sql`) that `demo` and `smoke` load: its rows join the ADR prose ("which team owns what ADR-10 changes?").

### PDFs, spreadsheets, Office files, email, images and recordings

A file that is not text is converted to text first, by a pinned converter, and that text is what the store keeps and
quotes; the original is kept too, and the converter's name and version are recorded (decision 111). Parsers come first;
a model only reads what has no text inside it.

![Rendered sources: a file or bucket object is routed to a source kind, a pinned converter renders it as text whose chunks carry a page, sheet and row, slide or time range, and the unchanged pipeline reads it; the original bytes and the converter are kept on record](docs/explainer/diagrams/renditions.svg)

| `format:` | Files | Converter | Evidence location |
|---|---|---|---|
| `pdf` | `.pdf` | text layer (pypdfium2, `owler[docs]`); `ocr: true` reads pages without one with Tesseract | `page 3` |
| `xlsx` | `.xlsx`, `.xlsm` | openpyxl (`owler[docs]`): one row per chunk with `_sheet` and `_row`; `map:` works as on CSV; `sheets:`, `header_row:` | `Owners!row 12, column team` |
| `docx`, `html` | `.docx`, `.html` | standard library, to markdown: headings, lists, tables; chart data as a table | section |
| `pptx` | `.pptx` | standard library: slides in order, speaker notes, tables, chart data | `slide 4` |
| `email` | `.eml`, mbox | standard library; header facts with the `email` pack, the body to S1 | section |
| `subtitles` | `.srt`, `.vtt` | standard library: one cue per line | `00:01:02.000-00:01:09.500` |
| `image` | `.png`, `.jpg`, `.tif`, ... | Tesseract OCR (`ocr: {lang: spa}` for another language) | `page 1` |
| `audio` | audio and video files | ffmpeg and the profile's `transcriber` role (Whisper, `owler[asr]`) | time range |

```yaml
extends: [core, email]
route:                                # optional: which kind a file is, by glob; else by its file type
  "finance/*.xlsx": budget
sources:
  budget: {format: xlsx, sheets: [Plan], map: [...]}
  contracts: {format: pdf, ocr: {lang: spa}, s1: true}
  mail: {format: email, s1: true}
```

```bash
uv tool install 'owler[docs]'         # PDF and Excel; Word, PowerPoint, HTML, email, subtitles need nothing extra
owler ingest inbox/                   # no --kind: route: globs, then the file type; unplaced files are listed as skipped
owler doctor                          # `converters`: which formats this machine can read
```

For audio, add a `transcriber` role to the models profile (`kind: whisper`, `model: mlx-community/whisper-large-v3-turbo`,
`language: en`), install `owler[asr]` and ffmpeg. `drift` re-renders a file only when its bytes changed.

### Files in a bucket: MinIO, S3

The material does not have to be on the machine that builds the ontology. An `s3` connection in the same profile
points at AWS S3, MinIO or any S3-compatible store, and `owler ingest` takes an `s3://` URL instead of a path
(decision 112). Installing the service and creating buckets and accounts stays with you; Owler only reads.

```yaml
connections:
  lake:
    kind: s3
    endpoint: minio.internal:9000    # leave out for AWS; add region
    url_style: path
    use_ssl: false
    buckets: [notes]                 # s3://notes/... uses this connection
    key_id_env: OWLER_LAKE_KEY_ID    # or provider: credential_chain (AWS profile, SSO, instance role)
    secret_env: OWLER_LAKE_SECRET
```

```bash
owler connections list --check                              # 403 = wrong keys, 404 = no such bucket
owler ingest s3://notes/docs/ --kind notes --glob '**/*.md' --discover
owler drift                                                 # compares each object with the bucket now
```

Each object becomes one source (`s3://bucket/key`) and its bytes are copied into the store, so evidence still
re-verifies offline. Without `--kind`, PDFs, Office files, emails and the rest are routed and rendered exactly as
local files are. Reads go through DuckDB's `httpfs` extension (downloaded on first use).

### Operating models, glossaries, code and curated entries

Shipped schema packs add what a team's operating model needs; a domain lists them in `extends:` (decisions 84-92):

| Pack / flag | What it adds |
|---|---|
| `operations` | `Process`, `Step`, `Role`, `Rule`, `Capability`, `System` and verbs such as `performs`, `governs`, `runsIn`; `steps: true` on a markdown source reads numbered lists under "## Process: <name>" as ordered steps |
| `glossary` | `definition`, `alsoKnownAs`; `glossary: true` on a markdown source reads terms, definitions and other names (language, code identifiers); `glossary: true` on a class makes `check-graph` list entities without an entry |
| `locations` | `locatedInTable` (`connection:table`), `locatedInRepo` (`repo:path`), pipelines, object stores, semantic models; `owler locate` checks them |
| `authored: true` | a source of reviewed entries (`format: yaml` works too): its facts win over extraction on one-value predicates; conflicts go to review |
| `format: code` | `owler ingest-git REPO --files 'src/**/*.py' --kind K --commit TAG`: facts cite `path:lines @ commit` |
| verb metadata | `inverse`, `cardinality: {objects, subjects}` and `reason` on any predicate; `owler schema` prints them |
| `sections: true` | on a markdown source: the extractor and the support check see the headings a chunk sits under, so a stage written up in its own section can be tied to its process (`stageOf`) |
| redefining a pack's verb | a domain's own `performs` adds its domain and range to the pack's instead of hiding them; `replace: true` keeps only the domain's |
| `Thing` | as a domain or range: any class (the pack's `governs` uses it, so a rule can govern a domain's own business objects) |
| `aliases` | on a class or predicate: other names (`human`, `{text: persona, lang: es}`, `{text: people_tbl, code: true}`) the extractor sees |
| typed values | `range: integer`, `float`, `boolean` or `datetime` next to `string` and `date`, checked at the gate and in SHACL; `cardinality: {subjects: one}` on a value makes it unique |
| JSON Schema | `src/owler/schemas/schema.json` (`owler schema --json-schema`) for editor checks of `schema.yaml`; optional `id` and `name` at the top |

`examples/operations-mini` is a small reference domain for the first pack (no model needed).

```bash
owler path "#33" "@heidi"                         # the shortest chain of facts between two entities, with quotes
owler entity ADR-3 --predicate supersedes --depth 3   # a filtered neighbourhood
owler drift                                       # facts whose quote is gone from the file/table/repo; new items
owler consolidate --apply                         # one name, one thing: spelling variants, cross-class names, merge
                                                  # proposals by name rules; the categorizer only for open pairs;
                                                  # classes with `merge: {agent: true}`: the agent groups the rest
owler pack --max-tokens 30000 --out pack/         # a context pack (markdown + JSON-LD) for an agent to load
owler mcp --visibility customer --profile support # serve only what that audience may see (schema `visibility`)
owler map draft --from model.ossie.yaml           # a map: draft from an Apache Ossie model (or --from-db CONNECTION)
owler questions run --cmd 'claude -p --output-format json {prompt}' --out answers.json   # live agent: costs tokens
owler questions score answers.json                # correctness, forbidden names, verified citations, tokens
```

## Test it

```bash
uv run owler doctor                # checks schema, DuckDB, key, model server, embeddings, chat, categorizer
uv run owler demo                  # fresh store from examples/software-gold50 (the default dataset) and what it knows
uv run owler demo --offline        # same, no servers: hash embeddings + recorded model answers
uv run pytest                      # offline end-to-end tests on examples/software-gold50
uv run ruff check src tests scripts examples   # lint (rules pinned in pyproject.toml)
git config core.hooksPath scripts/hooks         # once per clone: ruff + offline tests before each commit
uv run owler --json smoke          # hermetic end-to-end with thresholds (exit 2 if one fails)

# then explore the store the demo built
H=~/.owler/demo                                   # or: uv run owler -w demo ...
uv run owler --home $H entity ADR-7              # cited assertions
uv run owler --home $H entity team/data          # a team from the team database, its lead and components
uv run owler --home $H search "which storage did we choose"
uv run owler --home $H sparql 'SELECT ?k WHERE { ?d a o:Decision ; o:status "accepted" ; o:key ?k }'
uv run owler --home $H sql "select predicate, origin, count(*) from assertion group by all"
uv run owler --home $H evidence <assertion_id>   # re-verified against the stored source
uv run owler --home $H cq                        # competency questions
uv run owler --home $H contradictions            # denied facts, facts only a replaced document states, one-value conflicts
uv run owler --home $H dashboard --out /tmp/owler.html --open   # one read-only HTML page: graph, quotes, schema, checks
uv run owler --home $H ingest docs/ --kind adr --dashboard /tmp/owler.html   # refresh the page after any write (or set OWLER_DASHBOARD)
uv run owler --home $H eval                      # precision/recall, categorizer AUC, provenance
uv run owler --home $H proposals                 # quarantined candidates (what the gate refused, and why)
uv run owler --home $H export --format parquet --out /tmp/snap     # portable snapshot incl. raw sources
uv run owler --home /tmp/new init --domain examples/software-gold50 && uv run owler --home /tmp/new import-parquet /tmp/snap
uv run owler --home $H migrate                  # upgrade a store from an older owler (readers refuse it until then, exit 3)

# ingest your own data (stop `owler mcp` first: DuckDB allows one writer)
uv run owler -w mine ingest path/to/file.json --kind github_issues
uv run owler -w mine ingest-git .
```

MCP (Claude Code): `.mcp.json` is committed and serves the whole workspace (`owler mcp`); build the demo ontology with
`uv run owler demo --offline` and start Claude Code from this directory. Tools, test prompts and troubleshooting: `docs/mcp-testing.md`.

Exit codes: 0 ok, 1 error, 2 check failed (cq/verify/eval/smoke), 3 dependency missing.

## Your own domain

A domain is a directory: `schema.yaml` (classes, predicates, source kinds), `mappers.py` (S0 functions
`def f(rec: Record) -> list[Candidate]`), optional `cqs.yaml`, `gold.yaml`, `shapes_extra.ttl`. `owler inspect <dir>`
profiles data for an agent drafting these. Mapper code is executed without a sandbox: review it.

## Measured on software-gold50 (recorded 2026-11-16, re-recorded after decisions 96, 97 and 113)

S1 by Haiku through the headless harness (decision 78), the 4-bit Decision-2.0 categorizer, hashing embeddings.
The offline replay (`s1_cache.jsonl`) reproduces the same numbers.

| Metric | Value | Note |
|---|---|---|
| Provenance completeness | 1.00 | every accepted assertion re-verifies against its source, table rows included |
| S0 recall | 1.00 | 367 gold facts: 322 from files, 45 from the team database; 0/9 S0 negatives emitted |
| S1 precision / recall | 1.00 / 0.958 | 68 of 71 gold facts (8 of 8 rejected alternatives), no false one. Still missed: three implicit `affects` facts (ADR-13 -> Gate never extracted; ADR-8 -> MCP server refused as low support, only the title states it; ADR-23 -> Mapper registry varies by run) (decision 113) |
| S1 negatives accepted | 0 / 20 | negated, counterfactual, hypothetical and decoy statements |
| Categorizer AUC | 0.944 | 71 true vs 1 wrong S1 candidate reached the support check; the wrong one was refused |
| Triage accuracy / coverage | 0.946 / 0.685 | 37 of 54 issues answered; the rest go to review as low confidence |
| Competency questions | 28 / 30 | 3 of the 4 table questions pass; failed: cq25 (two issues triaged wrongly with confidence), cq28 (ADR-8 -> MCP server refused as low support) |

On real prose: first real-data trial precision 0.97 (Haiku) vs 0.28 (Nemotron) on the same prompts (decision 74).
One annotator, one run per recording. Floors in `gold.yaml` are regression guards, not quality claims.

## Known limitations
- Input limits (`config.json` or `owler init` flags): `s1_max_chars` (3500) per S1 call, `s1_overflow` = `window`
  (default: long chunks go in overlapping windows, nothing dropped) or `truncate`; `triage_max_chars` (2000, head only).
  Every cut is counted in the ingest stats (`s1_truncated_*`, `s1_windows_extra`, `triage_truncated*`) and warned on stderr.
- The gate protects precision, not recall: a fact the extractor leaves out is simply missing.
- The quote chosen by S1 can be a nearby sentence that does not itself state the fact; the categorizer checks the
  fact against the whole chunk plus document title. Evidence-sentence selection is not verified.
- Categorizer probabilities are uncalibrated (ranking only); thresholds are set per model in the profile.
- Hash embedder is a test fallback only; real runs should use an embeddings engine.
- DuckDB is single-writer: while `owler mcp` is running, ingestion is refused with a clear message (stop the server first).
- Entity/text search is brute force (cosine over all entity embeddings, keyword match over chunks): fine for thousands of rows, not millions. DuckDB `vss` (HNSW) and `fts` (BM25) are the upgrade path; both are extensions that download once.
- Rendered files: tables inside PDFs come out as plain text, there are no bounding boxes, a picture or chart without
  data is not read (no vision model), and email attachments are not sources of their own (decision 111).
- Buckets are tested against MinIO, not AWS S3 itself; the store itself stays local (decision 112).
- No distributed mode, no reasoning beyond SHACL/SPARQL.

## Choosing models (the models profile)

Tasks ask for a role; the profile says which engine serves it. Roles: `s1_extractor`, `s1_discoverer`, `embedder`,
`categorizer`, `transcriber` (Whisper, for `format: audio`). To try another generator change one line under `roles` (for example `s1_extractor: qwen`), or set
`OWLER_LLM_MODEL=<name>` for one run. Per engine: `api_key_env` (which variable holds its key) and, on categorizers,
`thresholds` (`support_min`, `triage_min`: they depend on the model, decision 51). Chat engines can pass
`chat_template_kwargs` (e.g. `{enable_thinking: true}`, which with oMLX also needs `json_mode: free`; decision 54). `owler doctor` prints what each role
resolves to and warns if an endpoint is not on this machine. A replay of recorded answers only works for the models
that were recorded (decision 25), which is why replay loads `recorded-with.yaml`.

Decisions 61 and 75 compare the models tried; the golden set alone does not predict yield on long real documents.

### A coding agent as the extractor (no model server, decision 74)

An engine of kind `agent` (`profiles/claude-agent.yaml`: Haiku for both extraction roles, hash embeddings, no
categorizer) has no server. With `harness: {name: claude-code}` (the shipped profiles), `owler ingest` asks `claude -p`
itself, one call per batch, and reports tokens and cost (decision 78). Without a harness, the manual path:

![Agent harness: owler ingest batches the missing prompts, calls claude -p per batch in parallel, validates every answer, caches it and replays it through the unchanged pipeline](docs/explainer/diagrams/agent-harness.svg)


```bash
uv run owler agent prompts DOCS --kind doc --glob '**/*.md' [--discover] --out batches/   # reads the store only
# one subagent per batches/batch-NNN.json, with the text in batches/TASK.md -> answers-NNN.json
uv run owler agent answers batches/                     # validates against the output schema, loads the cache
uv run owler ingest DOCS --kind doc --glob '**/*.md'    # every S1 answer is a cache hit; same filters and gate
```

Claude Code runs the middle step with the skill `.claude/skills/owler-agent-extract`. Without answers, `ingest`
stops with `AgentAnswerMissing`. Your documents go to the agent's provider. Measured so far (small samples): first
real-data trial precision 0.97 (29/30) against Nemotron's 0.28; golden set precision 1.00, recall 0.958 (see
"Measured on software-gold50").

## Reviewing proposals

![Life of one candidate: schema, modality, self loop and quote checks, entity matching, the gate and the support check; a failed check sends it to review with a reason](docs/explainer/diagrams/lifecycle.svg)

```
uv run owler review list                      # pending items (quarantined facts, merges, schema suggestions)
uv run owler review show <id>                 # with the quote and its surrounding text
uv run owler review accept <id> --note "why"  # facts are re-checked against the source and the shapes
uv run owler review reject <id> --note "why"
uv run owler review reject-all --kind quarantine --reason low_support --note "categorizer was right"
```
Agents get the same through MCP when started with `owler mcp --allow-review` (read-only otherwise).

### Checking the whole graph after reviews

The gate checks each fact with its neighbours at write time. A merge, a retraction or a tightened shape can still
break a rule later (two titles, a missing required field). `owler check-graph` checks the whole store (exit 2 on
violations) and saves its result next to the store; `owler stats` shows it under `graph_check`, with `stale: true`
once a review was accepted or the schema or `shapes_extra.ttl` changed. `--if-needed` skips when nothing changed,
so a schedule can call it often (decision 59):

```
# cron: every hour; the log shows the last result, exit 2 means violations to review
0 * * * *  cd ~/some-project && owler --json check-graph --if-needed >> .owler/check-graph.log 2>&1
```

With launchd, run the same command from a `StartInterval` job; in CI, run it after the step that applies reviews.
