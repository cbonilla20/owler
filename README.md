<p align="center"><img src="assets/brand/owler-logo.svg" width="140" alt="Owler logo: an owl head made of graph nodes"></p>

# Owler

[![CI](https://github.com/cbonilla20/owler/actions/workflows/ci.yml/badge.svg)](https://github.com/cbonilla20/owler/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
![Python 3.12+](https://img.shields.io/badge/python-3.12%2B-blue.svg)

**Turn a project's documents, tables and code into a knowledge graph where every fact quotes its source.**

Owler pairs a coding agent with a deterministic engine. Models read your material and *propose* facts; the engine
*decides* which ones enter the graph, by rules you can read. People and AI agents then query the graph from the CLI
or over MCP, and every answer comes with the exact sentence (or table row) it rests on.

Three rules hold for every fact in an Owler store:

- **It quotes its source.** The quote is checked against the stored text when the fact is written, and can be
  re-checked offline at any time (`owler evidence`, `owler verify`).
- **Models propose, the engine decides.** An extractor, an embedder and an optional classifier suggest and score;
  none of them writes. A schema and a gate accept or refuse each candidate.
- **Nothing refused is lost.** A candidate that fails a check waits in a review queue with its reason, for a person or
  an agent to accept, correct or reject.

A fact, as Owler stores it:

```
ADR-7 —supersedes→ ADR-3
  quote     "This decision supersedes ADR-3."
  modality  factual            (not negated, hypothetical or counterfactual)
  origin    S1, chunk adr-0007 (extracted by a model; passed quote, schema, gate and support checks)
```

## How it works

![Owler architecture: sources, S0 rules and table maps, the S1 extractor, pre-checks, entity matching, the S2 gate, the optional support check, the fact store and the query tools; refused candidates go to the proposals queue](docs/explainer/diagrams/architecture.svg)

Read the diagram left to right. A fact reaches the **Fact store** only along the middle row; every amber arrow up
goes to the **Proposals queue**.

| Step | Boxes in the diagram | What happens |
|---|---|---|
| 1. Collect | **Sources** → **Source store** | Files, PDFs, Office files, email, recordings, CSV and databases, objects in S3 or MinIO buckets. Each is stored by its SHA-256; a file that is not text is first rendered to text by a pinned converter. The text is split into chunks. |
| 2. Read | **Rules, maps, parsers** (S0) and **Extractor** (S1) | Anything with a structure (table rows, Mermaid diagrams, changelogs, numbered procedures, glossaries, curated entries) is parsed by rules, with no model. Only prose goes to the S1 extractor: a coding agent (Claude Code on Haiku) or any chat model. Both produce *candidates*: a proposed fact plus its quote. |
| 3. Check | **Pre-checks** → **Entity matching** → **Gate** (S2) → **Support check** | Cheap checks first: the predicate exists in the schema, the statement is factual, it is not a self loop, the quote is really in the text. Names are matched to known entities (key, alias, embedding). The gate checks types, allowed values and SHACL shapes against the fact's neighbours. Last, for model-extracted facts only, an optional classifier scores whether the quote supports the fact. |
| 4. Commit | **Fact store** | DuckDB: entities, assertions and the evidence behind each one. |
| 5. Use | **Query tools**, **Upkeep** | CLI, MCP server, SPARQL, paths between entities, context packs for agents, an HTML dashboard, audience-filtered views. Upkeep jobs keep the store true as sources change: `consolidate`, `drift`, `check-graph`, `verify`. |
| Refused | **Proposals queue** → **Review** | A refused candidate keeps its reason (`low_support`, `schema_gap`, ...). Accepting it re-runs the checks. Merge and schema proposals wait here too. |

The dashed boxes are **model roles**. Owler does not choose your models: it defines what each role must do, and a
models profile binds it to the engine you pick (a local server, an API, or a coding agent). Roles never write to the
store, so a weaker or different model costs recall, never correctness of what is stored.

## The four layers

| Layer | What it is | You work with it when |
|---|---|---|
| **Domain** | `schema.yaml` (classes, predicates, source kinds) and optional `mappers.py`, `cqs.yaml`, `gold.yaml` | you describe a new kind of material. A coding agent can draft it (`owler inspect`); you review it |
| **Engine** | S0 rules, S1 extraction, the check chain, the gate, the DuckDB store | never directly: it runs inside every `ingest` |
| **Harness** | the CLI, the MCP server, the review loop, `doctor`, models and connections profiles, the workspace | every day |
| **Test assets** | `examples/software-gold50`: a fictional software project (20 ADRs, 54 issues, 27 commits, a team database) with hand-labelled answers | you change Owler or a profile and want to know what moved (`owler smoke`) |

A full technical explainer, with every diagram, is [online](https://cbonilla20.github.io/owler/explainer/owler.html) (source in [`docs/explainer/`](docs/explainer/)).
Numbers like *(decision 78)* point to [`docs/decisions.md`](docs/decisions.md), which records why each choice was made.

## Contents

- [Quick start](#quick-start)
- [Daily use](#daily-use): workspace, new material, review, queries and upkeep
- [Sources](#sources): markdown, tables and databases, PDFs and Office files, buckets, schema packs
- [Models](#models): profiles, a coding agent as extractor, the optional categorizer
- [Your own domain](#your-own-domain)
- [Measured results](#measured-on-software-gold50)
- [Known limitations](#known-limitations)
- [Development](#development)
- [Further reading](#further-reading)

## Quick start

**Requirements:** Python 3.12+ and [uv](https://docs.astral.sh/uv/). Tested on an Apple M4 Max (macOS); CI runs
the offline tests on Linux.

**1. Install and try it offline** (no model, no server):

```bash
uv tool install git+https://github.com/cbonilla20/owler.git@v0.7.0   # or without @v0.7.0 for main
owler --version
owler smoke                  # the bundled golden domain with recorded model answers; runs every check
owler demo --offline         # builds ~/.owler/demo from the same example and shows what it knows
```

**2. Look around the demo store:**

```bash
owler -w demo entity ADR-7                            # an entity and its facts, each with its quote
owler -w demo search "which storage did we choose"
owler -w demo path ADR-10 @erin                       # decision -> component -> team -> lead, a quote per step
owler -w demo dashboard --out /tmp/owler.html --open  # one read-only page: graph, quotes, schema, checks
```

**3. Choose your models.** Extracting from new prose needs a model for the S1 extractor role. Which one is your
decision: cost, privacy and where your documents may go differ per project. A **models profile** records the choice
(decision 52); three ship as starting points:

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

Without a profile, Owler runs offline: hashing embeddings, no categorizer, and S1 only from recorded answers
(`smoke`, `demo --offline` and the tests still run).

**4. Ingest your own material:**

```bash
cd ~/some-project
owler -w mine init --domain ~/domains/mine                       # a new ontology in ~/.owler/mine; the domain is a
                                                                 # folder with a schema.yaml (see "Your own domain")
owler -w mine ingest docs --kind doc --glob '*.md' --report report.md   # what was accepted, refused and why
owler -w mine review list                                         # what waits for you
```

For material the schema does not cover yet, start with a discovery run: see
[New material](#new-material-discover-review-then-extract-strictly).

## Daily use

### Where things live: the workspace

Every ontology is a folder under `~/.owler/` (`OWLER_WORKSPACE` moves it), outside your projects and outside this
checkout, and is named by that folder: `owler -w NAME ...` opens it from any directory (decision 108).

```bash
owler workspace list                               # ontologies, their schema, size and state (locked while ingesting)
owler workspace import old/.owler/store --as sales # copy an existing store and its domain into ~/.owler/sales
owler -w software init --domain ~/domains/software # domain saved as an absolute path
owler report --source ARCHITECTURE                 # the ingest report again, for the whole store or some files
```

The CLI does not depend on this checkout or on the folder you run it in (decision 42). `owler --json doctor` prints
which files it used. For each setting, the first match wins:

| Setting | Comes from |
|---|---|
| Store (`--home`, `-w`) | `--home DIR`, `-w NAME` (= `~/.owler/NAME`), `OWLER_HOME` in the environment or in `./.env` of the folder you are in, else `~/.owler/default` |
| Domain (`--domain`) | `--domain`, the domain saved by `owler init` (absolute path), `OWLER_DOMAIN` (environment or `./.env`), else the bundled `examples/software-gold50` |
| Model keys | the environment, `./.env`, `~/.config/owler/.env`, this checkout's `.env`; each engine names its variable (`api_key_env`, default `OWLER_LLM_KEY`) |
| Models profile | `OWLER_MODELS`, the ontology's own `models.yaml` (`owler -w NAME profile install P --store`), `~/.config/owler/models.yaml`, this checkout's untracked `models.yaml` (never the current folder); none = offline mode |

Only `OWLER_*` keys are read from any `.env`, so running Owler inside another project never loads that project's
secrets. `OWLER_HOME` and `OWLER_DOMAIN` are taken only from the current folder's `.env`, never from the user or
checkout one. `OWLER_CONFIG_DIR` (or `$XDG_CONFIG_HOME/owler`) moves the user config folder.

### Agents over MCP

```bash
owler mcp                    # serve every ontology: owler_ontologies + an `ontology` argument on each tool
owler -w sales mcp           # serve one, with find_<class>/get_<class> tools from its schema
owler mcp --allow-review     # also let the agent work the review queue (read-only otherwise)
owler mcp --visibility customer --profile support   # only what that audience may see (schema `visibility`)
```

In this repository, `.mcp.json` is committed: build the demo with `owler demo --offline` and start Claude Code here.
Tools, test prompts and troubleshooting: [`docs/mcp-testing.md`](docs/mcp-testing.md). DuckDB allows one writer, so
stop `owler mcp` before an ingest.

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

### Reviewing proposals

Every candidate goes through the same checks, cheapest first. The first one it fails sends it to review with that
reason:

![Life of one candidate: schema, modality, self loop and quote checks, entity matching, the gate and the support check; a failed check sends it to review with a reason](docs/explainer/diagrams/lifecycle.svg)

```bash
owler review list                      # pending items (quarantined facts, merges, schema suggestions)
owler review show <id>                 # with the quote and its surrounding text
owler review accept <id> --note "why"  # facts are re-checked against the source and the shapes
owler review reject <id> --note "why"
owler review reject-all --kind quarantine --reason low_support --note "categorizer was right"
owler proposals                        # everything the gate refused, and why
```

The gate checks each fact with its neighbours at write time. A merge, a retraction or a tightened shape can still
break a rule later (two titles, a missing required field). `owler check-graph` checks the whole store (exit 2 on
violations) and saves its result next to the store; `owler stats` shows it under `graph_check`, with `stale: true`
once a review was accepted or the schema or `shapes_extra.ttl` changed. `--if-needed` skips when nothing changed,
so a schedule can call it often (decision 59):

```
# cron: every hour; the log shows the last result, exit 2 means violations to review
0 * * * *  owler -w mine --json check-graph --if-needed >> ~/.owler/mine/check-graph.log 2>&1
```

With launchd, run the same command from a `StartInterval` job; in CI, run it after the step that applies reviews.

### Queries and upkeep

```bash
owler entity ADR-3 --predicate supersedes --depth 3   # a filtered neighbourhood
owler evidence <assertion_id>                         # the fact's quote, re-verified against the stored source
owler sparql 'SELECT ?k WHERE { ?d a o:Decision ; o:status "accepted" ; o:key ?k }'
owler sql "select predicate, origin, count(*) from assertion group by all"
owler cq                                              # the domain's competency questions
owler contradictions                                  # denied facts, facts only a replaced document states, one-value conflicts
owler pack --max-tokens 30000 --out pack/             # a context pack (markdown + JSON-LD) for an agent to load
owler drift                                           # facts whose quote is gone from the file/table/bucket/repo; new items
owler consolidate --apply                             # one name, one thing: spelling variants, cross-class names, merges
                                                      # (name rules first; the categorizer only for open pairs;
                                                      # classes with `merge: {agent: true}`: the agent groups the rest)
owler export --format parquet --out /tmp/snap         # portable snapshot, raw sources included (import-parquet reads it)
owler migrate                                         # upgrade a store from an older owler (readers refuse it until then)
owler questions run --cmd 'claude -p --output-format json {prompt}' --out answers.json   # live agent: costs tokens
owler questions score answers.json                    # correctness, forbidden names, verified citations, tokens
```

`--dashboard /tmp/owler.html` on any write (or `OWLER_DASHBOARD`) refreshes the dashboard page after it.

## Sources

A domain lists its **source kinds** in `schema.yaml`; each has a `format:` that says how it is read. Prose goes to
the extractor; everything below is read without a model unless it says otherwise.

### Markdown: structured parts are parsed, not guessed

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
    sections: true                   # the extractor sees the headings a chunk sits under (decision 102)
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
owler map draft --from-db team_db     # draft a map: (or --from model.ossie.yaml, an Apache Ossie model)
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
uv tool install 'owler[docs] @ git+https://github.com/cbonilla20/owler.git@v0.7.0'   # PDF and Excel; the rest need nothing extra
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

### Code, curated entries and schema packs

Shipped schema packs add what a team's operating model needs; a domain lists them in `extends:` (decisions 84-92).
The same table lists the per-source and per-class options:

| Pack / option | What it adds |
|---|---|
| `operations` | `Process`, `Step`, `Role`, `Rule`, `Capability`, `System` and verbs such as `performs`, `governs`, `runsIn`; `steps: true` on a markdown source reads numbered lists under "## Process: <name>" as ordered steps |
| `glossary` | `definition`, `alsoKnownAs`; `glossary: true` on a markdown source reads terms, definitions and other names (language, code identifiers); `glossary: true` on a class makes `check-graph` list entities without an entry |
| `locations` | `locatedInTable` (`connection:table`), `locatedInRepo` (`repo:path`), pipelines, object stores, semantic models; `owler locate` checks them |
| `email`, `changelog`, `semantic_layer` | messages and correspondents; releases; semantic models |
| `authored: true` | a source of reviewed entries (`format: yaml` works too): its facts win over extraction on one-value predicates; conflicts go to review |
| `format: code` | `owler ingest-git REPO --files 'src/**/*.py' --kind K --commit TAG`: facts cite `path:lines @ commit` (`owler ingest-git .` reads the git log) |
| verb metadata | `inverse`, `cardinality: {objects, subjects}` and `reason` on any predicate; `owler schema` prints them |
| `sections: true` | on a markdown source: the extractor and the support check see the headings a chunk sits under, so a stage written up in its own section can be tied to its process (`stageOf`) |
| redefining a pack's verb | a domain's own `performs` adds its domain and range to the pack's instead of hiding them; `replace: true` keeps only the domain's |
| `Thing` | as a domain or range: any class (the pack's `governs` uses it, so a rule can govern a domain's own business objects) |
| `aliases` | on a class or predicate: other names (`human`, `{text: persona, lang: es}`, `{text: people_tbl, code: true}`) the extractor sees |
| typed values | `range: integer`, `float`, `boolean` or `datetime` next to `string` and `date`, checked at the gate and in SHACL; `cardinality: {subjects: one}` on a value makes it unique |
| JSON Schema | `src/owler/schemas/schema.json` (`owler schema --json-schema`) for editor checks of `schema.yaml`; optional `id` and `name` at the top |

`examples/operations-mini` is a small reference domain for the `operations` pack (no model needed).

## Models

### Profiles and roles

**The models are your decision.** Owler fixes the contract of each role (a JSON-schema answer, an embeddings vector, a
yes/no probability, a timed transcript) and checks every answer the same way, whatever produced it. You choose the
engines for your cost, privacy and hardware; the gate, the quote checks and the evidence rules do not change. The
models named in this README (Claude Haiku, Decision-2.0, Whisper) are the ones we measured, not
requirements, and every number in [Measured results](#measured-on-software-gold50) holds only for them.

Tasks ask for a **role**; the profile says which engine serves it:

| Role | Used for | Without it |
|---|---|---|
| `s1_extractor` | reading prose into candidates | S1 only from recorded answers |
| `s1_discoverer` | `--discover` runs (schema gaps, always to review) | `--discover` uses the extractor |
| `embedder` | matching names to entities, search | hashing embeddings (a test fallback) |
| `categorizer` | the support check, issue triage, open merge pairs | facts still pass the quote, modality and gate checks |
| `transcriber` | `format: audio` (Whisper) | an audio ingest stops (exit 3) and names the missing role |

To try another generator change one line under `roles` (for example `s1_extractor: qwen`), or set
`OWLER_LLM_MODEL=<name>` for one run. Per engine: `api_key_env` (which variable holds its key) and, on categorizers,
`thresholds` (`support_min`, `triage_min`: they depend on the model, decision 51). Chat engines can pass
`chat_template_kwargs` (e.g. `{enable_thinking: true}`, which with oMLX also needs `json_mode: free`; decision 54).
`owler doctor` prints what each role resolves to and warns if an endpoint is not on this machine. A replay of
recorded answers only works for the models that were recorded (decision 25), which is why replay loads
`recorded-with.yaml`.

Decisions 61 and 75 compare the models tried; the golden set alone does not predict yield on long real documents.

### A coding agent as the extractor

An engine of kind `agent` (`profiles/claude-agent.yaml`: Haiku for both extraction roles, hash embeddings, no
categorizer) needs no model server (decision 74). With `harness: {name: claude-code}` (the shipped profiles),
`owler ingest` calls `claude -p` itself, one call per batch, and reports tokens and cost (decision 78):

![Agent harness: owler ingest batches the missing prompts, calls claude -p per batch in parallel, validates every answer, caches it and replays it through the unchanged pipeline](docs/explainer/diagrams/agent-harness.svg)

The agent only answers prompts; every answer is validated and replayed through the same checks and gate as any
model's. Without a harness, the manual path:

```bash
owler agent prompts DOCS --kind doc --glob '**/*.md' [--discover] --out batches/   # reads the store only
# one subagent per batches/batch-NNN.json, with the text in batches/TASK.md -> answers-NNN.json
owler agent answers batches/                     # validates against the output schema, loads the cache
owler ingest DOCS --kind doc --glob '**/*.md'    # every S1 answer is a cache hit; same filters and gate
```

Claude Code runs the middle step with the skill `.claude/skills/owler-agent-extract`. Without answers, `ingest`
stops with `AgentAnswerMissing`. Your documents go to the agent's provider. Measured so far (small samples): first
real-data trial precision 0.97 (29/30) against Nemotron's 0.28; golden set precision 1.00, recall 0.958 (see
[Measured results](#measured-on-software-gold50)).

### The optional categorizer

A second, small model can check each extracted fact against its text, triage issues and decide open merge pairs.
Whether you run one, and which, is your choice. Without it, facts are still checked by quote, modality and the gate;
`eval` lists its metrics as not measurable. Any classifier behind a System One-compatible HTTP endpoint can fill the
role (engine kind `http_systemone`), with thresholds you set per model. The one we tested is Decision-2.0-Sol-2B, and
`owler categorizer setup` deploys it for the machine it runs on (decisions 82, 104):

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

## Your own domain

A domain is a directory:

| File | Required | What it holds |
|---|---|---|
| `schema.yaml` | yes | classes, predicates, source kinds and their options; `extends:` the packs it builds on |
| `mappers.py` | no | S0 functions `def f(rec: Record) -> list[Candidate]` for inputs a `map:` cannot express. Executed without a sandbox: review it |
| `cqs.yaml` | no | competency questions: the queries the graph must answer (`owler cq`) |
| `gold.yaml` | no | hand-labelled facts and floors for `owler eval` |
| `shapes_extra.ttl` | no | extra SHACL shapes for the gate and `check-graph` |

`owler inspect <dir>` profiles data for an agent drafting these. `examples/software-gold50` is the full reference;
`examples/operations-mini` the small one.

## Measured on software-gold50

Recorded 2026-11-16, re-recorded after decisions 96, 97 and 113, with one choice of models: S1 by Haiku through the
headless harness (decision 78), the 4-bit Decision-2.0 categorizer, hashing embeddings. Other models give other numbers;
`owler demo` with your profile, then `owler -w demo eval`, measures yours on the same gold. The offline replay (`s1_cache.jsonl`)
reproduces the same numbers.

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

- **Recall is the extractor's.** The gate protects precision, not recall: a fact the extractor leaves out is simply
  missing.
- **The quote may be a neighbour.** The quote chosen by S1 can be a nearby sentence that does not itself state the
  fact; the categorizer checks the fact against the whole chunk plus document title. Evidence-sentence selection is
  not verified.
- **Categorizer scores are a ranking.** Its probabilities are uncalibrated; thresholds are set per model in the
  profile.
- **Input limits** (`config.json` or `owler init` flags): `s1_max_chars` (3500) per S1 call, `s1_overflow` = `window`
  (default: long chunks go in overlapping windows, nothing dropped) or `truncate`; `triage_max_chars` (2000, head
  only). Every cut is counted in the ingest stats (`s1_truncated_*`, `s1_windows_extra`, `triage_truncated*`) and
  warned on stderr.
- **One writer.** DuckDB is single-writer: while `owler mcp` is running, ingestion is refused with a clear message
  (stop the server first).
- **Search is brute force** (cosine over all entity embeddings, keyword match over chunks): fine for thousands of
  rows, not millions. DuckDB `vss` (HNSW) and `fts` (BM25) are the upgrade path. The hash embedder is a test
  fallback only; real runs should use an embeddings engine.
- **Rendered files:** tables inside PDFs come out as plain text, there are no bounding boxes, a picture or chart
  without data is not read (no vision model), and email attachments are not sources of their own (decision 111).
- **Buckets** are tested against MinIO, not AWS S3 itself; the store itself stays local (decision 112).
- No distributed mode, no reasoning beyond SHACL/SPARQL.

## Development

```bash
uv sync                               # core only: no torch, no mlx
uv run owler profile install m4-omlx  # or edit profiles/*.yaml and point OWLER_MODELS at it
uv run owler doctor                   # checks schema, DuckDB, keys, model servers, embeddings, chat, categorizer
git config core.hooksPath scripts/hooks   # once per clone: ruff + offline tests before each commit

uv run pytest                         # offline end-to-end tests on examples/software-gold50
uv run ruff check src tests scripts examples   # lint (rules pinned in pyproject.toml)
uv run owler --json smoke             # hermetic end-to-end with thresholds (exit 2 if one fails)
uv run owler demo                     # fresh store from examples/software-gold50, with live models
uv run owler -w demo eval             # precision/recall, categorizer AUC, provenance
```

Exit codes: 0 ok, 1 error, 2 check failed (`cq`, `verify`, `eval`, `smoke`, `check-graph`), 3 dependency missing
(including a store that needs `owler migrate`).

## Further reading

| Document | What it covers |
|---|---|
| [Technical explainer](https://cbonilla20.github.io/owler/explainer/owler.html) | an interactive page with every diagram (source in [`docs/explainer/`](docs/explainer/)) |
| [`docs/decisions.md`](docs/decisions.md) | every design decision, numbered, with its reason |
| [`docs/roadmap.md`](docs/roadmap.md) | next steps and scenarios |
| [`docs/open-questions.md`](docs/open-questions.md) | open items |
| [`docs/environment/`](docs/environment/) | runtime and benchmarks: servers, models, memory |
| [`docs/adjudication.md`](docs/adjudication.md) | council adjudication |
| [`docs/README.md`](docs/README.md) | index of all docs |
