# Owler: technical explanation

> Style: about 80% of ASD-STE100 (short sentences, active voice, one term for one concept). Proper technical names stay as they are.
> Scope: the engine, how to run it, and the golden dataset. Updated for Owler 0.7.0 (decisions 1 to 113).
> Numbers are from runs between 2026-11-08 and 2026-12-20 on one Apple M4 Max. The datasets are small. Read each metric with that in mind.

## Terms used in this document

| Term | Meaning |
|---|---|
| **Source** | A raw input: a file (issues JSON, git log, ADR markdown, CSV, PDF, spreadsheet, email, recording), an object in a bucket, or the rows of a database query. Stored by its SHA-256 hash. |
| **Rendition** | The UTF-8 text that a converter makes from a file that is not text (PDF, Office file, email, image, recording). The store quotes the rendition and keeps the original. |
| **Converter** | A pinned parser or fixed model that makes a rendition. Its name, version and options are recorded with the source. |
| **Chunk** | A part of a source (one record, one commit, one markdown section). Facts point at chunks. |
| **Candidate** | A fact that someone proposes: subject, predicate, object, quote. It is not yet true. |
| **Assertion** | A candidate that passed every check. It has time columns and at least one evidence row. |
| **Evidence** | A verbatim quote, its place in the source (anchor), and a hash of the text around it. |
| **S0** | Deterministic input: Python mappers, table maps and parsers. No model. |
| **S1** | The extractor. A coding agent (Haiku) or an LLM reads prose and proposes candidates. |
| **Categorizer** | Decision-2.0-Sol-2B, 4-bit. An optional classifier that gives probabilities. It scores, it never writes facts. |
| **Gate (S2)** | The structural check plus SHACL validation on the new candidate and its 1-hop neighbours. |
| **Proposal** | A refused or uncertain item kept for review: quarantined fact, merge suggestion, schema suggestion. |
| **Domain** | A folder with `schema.yaml`, `mappers.py` and optional gold files. The engine itself has no domain knowledge. |
| **Gold set** | Facts and labels that a correct run must produce. Written by hand. |
| **Negative** | A statement that looks like a fact but must not become one. |
| **CQ** | Competency question: a SPARQL query with an expected answer. |
| **Oracle run** | A run where S1 and the categorizer are replaced by the gold answers. |
| **Replay cache** | Recorded model answers (`s1_cache.jsonl`). It makes offline runs repeat a live run. |
| **Floor** | The lowest metric value that a run may have before a test fails. |
| **Core schema** | Classes and predicates that are true in any domain. Owler ships them. A domain extends them. |
| **Domain pack** | The classes and predicates that one domain adds to the core. |
| **Discovery** | A run where the extractor may say that nothing in the schema fits. Its answers go to review only. |
| **Schema gap** | A refused discovery candidate: a relation or a kind of thing that the schema cannot hold yet. |
| **Block facts** | Facts that a parser reads from Mermaid flowcharts and folder trees (S0). |
| **Correction** | A reviewer's fix to a refused candidate. Every check runs again. The origin is `review`. |
| **Agent engine** | An extractor with no model server: a coding agent answers the S1 prompts. Owler checks the answers. |
| **Harness** | The adapter that calls a coding agent headlessly, one call per batch of prompts (`claude -p`, or any CLI). |
| **Table map** | The `map:` block of a tabular source. It turns each row into facts with no Python. |
| **Connections profile** | `connections.yaml`: where the databases and buckets are. The user owns it, like `models.yaml`. |
| **Workspace** | The folder `~/.owler/`. Each ontology is one folder in it, outside every project. `-w NAME` opens one. |
| **Snapshot** | The rows that one database read returned, stored as canonical JSONL. Evidence points at it. |
| **Store format** | The version of the DuckDB layout (now 3). Older stores are migrated, newer ones are refused. |
| **Schema pack** | A schema file that Owler ships and a domain can extend: `core`, `operations`, `glossary`, `locations`, `semantic_layer`, `changelog`, `email`. |
| **Verb metadata** | `inverse`, `cardinality` and `reason` on a predicate. The gate enforces the cardinality. |
| **Authored source** | A source with `authored: true`: curated entries. On a one-value predicate they win over extracted facts. |
| **Origin** | Where an ingest run read a source: a file path, a database connection, or a repository and commit. `drift` reads it again. |
| **Audience view** | A copy of the store that holds only what one audience may see (`visibility`, `profiles`). |
| **Context pack** | The most central entities, their facts and one quote each, cut to a token budget, for an agent to load. |

## 1. Purpose

Owler turns a project's documents, tables and code into a knowledge graph. Every fact in the graph quotes its source. Owler pairs a coding agent with a deterministic engine: models read the material and propose facts; the engine decides which facts enter the graph, by rules that a person can read.

The work is shared. The agent drafts the schema and the mappers. The engine ingests the data, validates each fact and stores it. Developers and AI agents then query the graph through a CLI or an MCP server. Every answer is anchored to a verifiable, verbatim quote from the source.

Owler has four layers:

| Layer | What it is |
|---|---|
| **Harness** | CLI (`--json`), MCP server, review loop, dashboard, `doctor`, models and connections profiles, the agent harness, tests |
| **Engine** | S0 mappers and table maps, S1 extraction, filter chain, alignment, gate, DuckDB store |
| **Domain** | A folder with `schema.yaml` (and `mappers.py` when a source needs code). The engine has no domain knowledge |
| **Test assets** | The golden dataset that measures the other layers (section 7) |

Three rules shape the design:

1. **A model proposes. A deterministic gate decides.** The LLM never writes to the store directly.
2. **Unknowns do not change the schema.** Anything the schema cannot hold goes to a proposal queue.
3. **Humans and agents use one surface.** The CLI (`--json`) and an MCP server give the same answers.

The anchor domain is software projects: issues, pull requests, commits, architecture decision records (ADRs), changelogs, design documents and the team tables around them.

## 2. Main parts

Ingest first stores each source by its SHA-256 hash and splits it into chunks. A source is a file, an object in an S3 or MinIO bucket, the rows of a database query, or a file of a git repository at a pinned commit. A file that is not text is first rendered to text by a pinned converter. The S0 mappers read structured records. Table maps turn rows from CSV, JSON, YAML or a database into facts. S0 parsers read the Mermaid flowcharts, folder trees, changelogs, numbered procedures, glossaries and Apache Ossie model files. The S1 extractor reads prose only. It sees only the predicates that its source lists, in one pass or in several. Both emit candidates. Every candidate takes the same write path to the fact store. Refused candidates go to the proposals queue. When a reviewer accepts a proposal, the engine runs every check again.

![architecture](diagrams/architecture.svg)

| Part | Job | Where |
|---|---|---|
| Source store | Keep raw bytes by SHA-256 and split them into chunks with locators. `owler verify` reads it again. | `sources.py` |
| Converters | Make a text rendition of a PDF, spreadsheet, Word, PowerPoint, HTML, email, subtitle, image or recording file. Chunks carry a location: page, `sheet!row`, slide or time range. | `media.py` |
| Routing | `owler ingest DIR` without `--kind`: give each file a source kind from the schema's `route:` globs, then from its file type. List the rest as skipped. | `engine.py`, `schema.py` |
| Buckets | Read objects from AWS S3, MinIO or any S3-compatible store through DuckDB `httpfs`. Copy their bytes into the source store. | `blobs.py` |
| S0 mappers | Read structured records and emit candidates. No model. | `<domain>/mappers.py` |
| Table maps | A `map:` in `schema.yaml` turns each row of a `csv`, `json` or `sql` source into facts. The quote of a fact is the row's `"column": value` pair. | `tables.py` |
| Connections | Read a database read-only (SQLite, DuckDB; Postgres and MySQL through DuckDB), or name a bucket. Store the rows as a sorted JSONL snapshot. | `connections.py` |
| Changelog parser | Read Keep a Changelog headings and bullets into `Release` facts. | `changelog.py` |
| Block parsers | With `blocks: true`: a Mermaid arrow becomes `dependsOn`; a subgraph, a list box or a folder level becomes `partOf`. The labels are the names. The extractor does not see these blocks. | `blocks.py` |
| Step parser | With `steps: true`: a numbered list under "Process:", "Runbook:" and similar headings becomes `Step` entities with `stepOf`, `position` and `precedes`. | `steps.py` |
| Glossary parser | With `glossary: true`: each heading is a term, its first paragraph a definition, an "Aliases:" line other names with their language and a code flag. | `glossary.py` |
| Ossie parser | With `ossie: true`: datasets, fields, metrics and joins of an Apache Ossie model, each fact quoting the model's line. `owler map draft --from` drafts a schema from the same file or from a database catalog. | `ossie.py` |
| Code sources | `owler ingest-git REPO --files GLOB --commit REF`: each file at that commit is one source; evidence shows `path:lines @ commit`. | `sources.py` |
| S1 extractor | Ask the `s1_extractor` role through a JSON schema. Label each fact with a `modality`. Run only on source kinds with `s1` set. A list there limits the prompt to those predicates and to the classes that they use; a list of lists runs one prompt per list. With `sections: true` the prompt also names the headings above the chunk. `--discover` uses the `s1_discoverer` role. Cache each answer for replay. | `s1.py`, `llm.py` |
| Agent harness | For an `agent` engine: collect the prompts with no cached answer, write them in batches, call a coding agent headlessly for each batch in parallel, validate every answer, and load the cache. | `harness.py`, `agent.py` |
| Engine | Run ingest for each chunk. Run the commit path for each candidate. | `engine.py` |
| Pre-checks | Schema check, then the filter chain (modality, self loop, quote, co-listed names, definition shape). Each refusal has one reason. | `engine.py`, `pipeline.py` |
| Entity matching | Find the existing entity for a name: key, alias, then embedding. A near match becomes a merge proposal. | `align.py`, `embed.py` |
| Gate (S2) | Check classes, ranges, enums, and SHACL shapes on the delta, including `cardinality` on both ends of a predicate. An extracted second value next to an authored one is refused as `contradicts_authored`. | `s2.py`, `schema.py` |
| Categorizer | Optional. Give P(yes) that a quote states an S1 fact. Give triage labels for S0 records. Decide merge pairs that the name rules leave open. `owler categorizer setup` starts a local one on macOS, Linux or Windows (MLX or PyTorch), or binds a remote server. | `categorizer.py`, `categorizer_setup.py`, `categorizer_server*.py` |
| Thresholds | One resolver for every threshold, with its source: models profile, store config, environment, or `schema.yaml` per predicate. | `thresholds.py` |
| Fact store | One DuckDB file: entities, assertions, evidence, aliases (with language and code flag), proposals, runs and the LLM cache. A versioned format with migrations. Parquet with a manifest is the export format. | `db.py`, `store.py` |
| Schema | A domain's `schema.yaml` extends Owler's core (`Component`, `Concept`, `partOf`, `dependsOn`, `informs`) and optional packs. The domain's own definitions win; a redefined pack verb keeps the pack's domain and range too. | `schema.py`, `schemas/*.yaml` |
| Review | List, accept, correct or reject proposals. Rename entities. Accept and correct run the commit path again. | `review.py`, `review_cli.py` |
| Consolidate | The clean-up step after ingest. Merge spelling variants of one name; merge a name that S1 filed under two classes into the best supported one; decide pending merge proposals by name rules, then by the categorizer only when it is sure; for classes with `merge: {agent: true}`, ask the agent which names are one person or thing. | `consolidate.py`, `sameness.py`, `identity.py` |
| Drift | Read every source again from its origin and list facts whose quote is gone and new items not ingested yet. | `drift.py` |
| Graph walks | The shortest chain of facts between two entities; an entity's neighbourhood filtered by predicate, class and depth. | `graph.py` |
| Locations | Check that a `locatedIn*` value (a table, a repository path) still exists. | `locations.py` |
| Audience views | Serve only what an audience may see, from a separate in-memory copy. | `audience.py` |
| Context pack | Rank entities by PageRank and fill a token budget with their facts and quotes. | `pack.py` |
| Question battery | An agent answers natural-language questions with or without the Owler tools; a scorer checks names and verbatim citations. | `questions.py` |
| Report | After ingest: accepted facts with quotes, refusals by reason, hints, and possible schema additions from discovery. | `report.py` |
| Surfaces | CLI, MCP server (read-only by default), SPARQL over an RDF view built on demand (with PROV-O and Dublin Core terms), competency questions, a full-graph SHACL check, contradictions. | `cli.py`, `mcp_server.py`, `query.py`, `contradictions.py` |
| Dashboard | One self-contained, read-only HTML page: the graph, every quote verified again, the schema, refusals and checks. It refreshes after each write. | `dashboard.py` |
| Roles | `models.yaml` binds roles (extractor, discoverer, embedder, categorizer, transcriber) to engines. An ontology may carry its own `models.yaml`. Readers open the store without the domain code or any model. | `roles.py`, `config.py`, `store.py` |
| Workspace | Each ontology is a folder under `~/.owler/`. List, import and lock them; the MCP server serves all of them. | `workspace.py`, `paths.py` |

The categorizer scores all S1 facts of a chunk in one call, before the checks. The support check compares this score with the floor at the end. Without a categorizer, the support check and triage are skipped and reported as skipped.

The code is about 12,600 lines of Python 3.12 in 55 modules.

### Names in the diagrams

The diagrams use plain names. The text uses the technical terms. Both mean the same part.

| In the diagrams | In the text |
|---|---|
| Rules, maps, parsers | S0 mappers, table maps, block and changelog parsers |
| Extractor | S1 extractor (agent or LLM) |
| Pre-checks | Schema check and filter chain |
| Entity matching | Alignment |
| Gate | S2 gate |
| Support check | Categorizer support check |
| Fact store | Store |
| Query tools | Surfaces (CLI, MCP, SPARQL) |
| Held fact | Quarantined candidate |
| Rules-only run | S0-only run |

### Pluggable roles

Each model-backed part is a **role**. `models.yaml` binds a role to an engine. A new engine needs no code change when it meets the role's contract.

**The user of Owler chooses the models.** Owler fixes what each role must return and checks every answer in the same way. Cost, privacy, hardware and where documents may go are different for each project, so the choice stays with the project. The models in the table below are the ones that we measured. They are one choice, not a requirement, and the metrics in section 7 apply only to them.

| Role | Contract | What we tested (one choice, not a requirement) |
|---|---|---|
| `s1_extractor` | A chat endpoint that follows a JSON schema, or an `agent` engine whose answers pass the same schema | Claude Haiku through `claude -p` (decision 75). Local models (Nemotron, Qwen, Spark) stay as options |
| `s1_discoverer` | The same contract. Only `ingest --discover` uses it, and its output goes to review only | Claude Haiku. Without it, `s1_extractor` is used |
| `embedder` | OpenAI-compatible embeddings endpoint, or `hash` | embeddinggemma-2 (768 dimensions) on the tested machine; `hash` in `claude-agent` |
| `categorizer` | Yes/no and choice answers with a probability for each option | Optional. Decision-2.0-Sol-2B (4-bit MLX on Apple Silicon, the original with PyTorch elsewhere) behind an HTTP server, or none |
| `transcriber` | Speech to text with timestamps, temperature 0 | Whisper (`mlx-whisper` or `faster-whisper`). Only `format: audio` needs it |
| Store | One file with ACID writes and vector columns | DuckDB, with Parquet export |

The engine knows roles, not model names. Three profiles ship with Owler: `claude-agent` (no server), `openai-compatible` (a template for any server) and `m4-omlx` (the tested machine). `owler profile install NAME` copies one to `~/.config/owler/models.yaml`; with `-w NAME ... --store` it goes into that ontology only (decision 110). A key is sent only to loopback hosts unless a flag allows more.

### A coding agent as the extractor

Local models reached 0.28 to 0.55 precision on real prose. Claude Haiku reached 0.97 on the same prompts (decision 74). So an engine of kind `agent` has no server: a coding agent answers the S1 prompts, and Owler checks the answers like any model output.

![agent harness](diagrams/agent-harness.svg)

- With a `harness` in the profile, `owler ingest` asks the agent itself (decision 78). It collects only the prompts that have no cached answer. It writes batches of 15. It calls `claude -p` with no tools, no MCP servers and no settings, and asks for the reply in a JSON schema. Eight batches run in parallel.
- A batch is stored only when every answer passes its output schema. A failed batch is retried. Then the ingest stops with exit 2, and the answered batches stay in the cache. A second run asks only for the rest.
- Every call is logged with tokens, cost and seconds. The ingest output reports the totals.
- The prompt and the checks do not change. The same quote, modality and gate rules apply. The answers are cached under the model name, so a replay is exact.
- Without a harness, the manual path stays: `owler agent prompts`, subagents answer the batches, `owler agent answers` loads them.
- Other harnesses: kind `command` (any CLI from a template), or a package that registers under the entry point `owler.harnesses`.

On the golden set, a fresh store took 72 prompts in 5 batches, 30 seconds and $0.03. S1 precision was 1.00 and recall 0.937. The headless call carries about 1,100 tokens of harness context; a subagent carried about 20,000.

### Tables and databases

A table already has its structure. A model is not needed to read it, and a Python mapper for each table is a barrier for the data owner. So a tabular source has a `map:` (decision 80), and a database is read through a connections profile (decision 81).

![tables](diagrams/tables.svg)

- **What to read** is in the domain: a source with `format: sql`, a `query`, and a `map:`. A map lists, for each row, the entity (class, `key` or `label` template), its facts (a literal template, or a link `{class, key|label}`) and an optional `valid_from` column.
- **Where to read** is the user's: `connections.yaml` (`owler connections init`). Kinds: `sqlite`, `duckdb`, `postgres`, `mysql`. Credentials come only from an environment variable (`dsn_env`). A `dsn` field in the file is refused.
- `owler ingest-db NAME` runs each query read-only. It stores the rows as a sorted, canonical JSONL snapshot and splits it into one chunk per row. The same rows give `unchanged`. New rows give a new source.
- The quote of each fact is the `"column": value` pair, exactly as it is in the row's JSON. So `owler verify` and the dashboard check table facts like prose facts.
- A fact whose column is empty is skipped. The facts take the same write path and match the entities from prose: a component name from an ADR and the same name in an ownership table are one entity.

The golden domain has a team database (`data/team.sql`). Its rows give 45 facts, and four competency questions join them with the issues and the ADRs.

### Rendered files and buckets

Most project knowledge is not in markdown. It is in PDFs, spreadsheets, slide decks, email and recordings. Owler reads these files with one rule: a file is converted to text once, by a converter on record, and every later rule stays the same (decision 111).

![renditions](diagrams/renditions.svg)

- **Routing.** `owler ingest DIR` without `--kind` gives each file a source kind. It uses the schema's `route:` globs first, then the file's first bytes, then its extension. A file that matches nothing, or a format that two kinds share, is listed as skipped with the reason. Owler does not guess.
- **Converters.** Parsers come first. Word, PowerPoint, HTML, email and subtitles need only the standard library. PDF text and Excel need the extra `owler[docs]`. Only a page without text (OCR with Tesseract) or a recording (ffmpeg and Whisper at temperature 0) needs a model. A chart in a Word or PowerPoint file becomes a table of its data; no vision model looks at a picture.
- **The rendition is the source text.** Chunks, quotes, `verify`, `evidence` and the gate work on it as on markdown. A spreadsheet row is one chunk, so a `map:` works on it as on CSV.
- **Location.** Evidence shows where the quote is: `page 3`, `Owners!row 12, column team`, `slide 4`, or a time range.
- **On record.** The original bytes go to the source store. The run records `original_sha256` and the converter's name, version and options. `drift` compares the original bytes first and renders again only a changed file.
- **Email.** The `email` pack reads header facts (sender, recipients, reply chain, date, subject) with no model. Each fact quotes its header line. The body goes to S1.

A file does not have to be on the machine that builds the ontology. An `s3` connection in `connections.yaml` points at AWS S3, MinIO or any S3-compatible store, and `owler ingest s3://bucket/prefix/` reads from it (decision 112). Keys come from environment variables or the AWS credential chain. Each object is one source, and its bytes are copied into the store, so evidence still re-verifies offline and `drift` compares the object with the bucket. Owler only reads. The store itself stays local.

Real files checked by hand (not committed): a 4-page meeting PDF, a calendar PDF with no blank lines, a Word essay with 2 tables, a workbook of 13 sheets and 858 rows, two HTML pages. Each one rendered twice to the same text. Buckets were tested against MinIO; AWS S3 itself is not tested.

### Operating models: packs, verbs and procedures

A comparison with a hand-authored ontology (2026-11-16) showed what prose never names as kinds: processes, roles, rules, and the order of steps. Decisions 83 to 103 close that gap. The roadmap's second pass holds the steps.

- **Packs.** `extends: [core, operations]` adds `Process`, `Step`, `Role`, `Rule`, `Capability` and `System`, with verbs such as `performs`, `governs`, `triggers` and `stageOf` (84, 102). Other packs: `glossary` (terms and their other names, 90), `locations` (where an entity lives: a table, a repository path, a pipeline, 92), `semantic_layer` (datasets, fields and metrics of an Ossie model, 95). `Thing` as a domain or range means any class, so a pack verb can reach a domain's own classes (101).
- **Verb metadata.** A predicate may name its `inverse` (`partOf` reads back as `hasPart`), a `cardinality` on both ends and a `reason`. The gate compiles `subjects: one` to a SHACL shape, so a second claimant is refused (83).
- **Redefinition.** When a domain defines a verb that a pack also defines, the merged verb keeps both domains and ranges. Before, the domain's verb hid the pack's: in the second trial no role performed anything (100). An inherited inverse gives way to a domain predicate of the same name (98).
- **Procedures.** `steps: true` reads numbered lists under a process heading into ordered `Step` entities. A competency question can ask for rows in order (84).
- **Section context.** With `sections: true`, S1 and the support check see the headings above a chunk ("Section: Workflows > Review and apply"). Quotes still come from the chunk only (102).
- **Curated next to extracted.** A source with `authored: true` is reviewed truth. On a one-value predicate an extracted second value is refused as `contradicts_authored`; a later authored entry retracts a conflicting extracted fact and files it for review (91).
- **Code as evidence.** `owler ingest-git` stores each file at a pinned commit. A fact cites `path:lines @ commit` and re-verifies offline (89).
- **One name, one thing.** S1 picks a class per chunk, so one name can split across classes. `owler consolidate` merges the S1-only entities of a name into the one with most facts when every fact fits its class; deterministic, authored and reviewed entities never move (103). `consolidate` is now the clean-up step after ingest: name rules first (spelling, acronyms, vendor words; numbers, negation and code names keep two names apart), the categorizer only for pairs that the rules leave open and only when P is 0.95 or more (or 0.30 or less), and an agent for people and other classes marked `merge: {agent: true}` (106, 109).
- **Drift.** `verify` proves that a quote matches the stored copy. `owler drift` proves more: it reads each source again from its recorded origin (file, database, repository HEAD) and lists facts whose quote is gone and items not ingested yet (88).

On the second real project, a fresh blind run with these changes (roadmap step 36, one run, one labeller) found 5 of 7 processes (3 before), kinds 1.00, verbs 0.95 (0.85) and fact precision 0.86 strict on 100 blind-labelled facts. `consolidate` merged 35 entities and refused none.

### Views for audiences and agents

- **Audience views.** `visibility` (`public` < `customer` < `internal`) and `profiles` mark classes, predicates and sources. `owler mcp --visibility customer` builds a separate in-memory copy that holds only visible rows, so no tool can leak what the copy does not contain (86).
- **Context pack.** `owler pack --max-tokens N` ranks entities by PageRank and adds their facts, each with its shortest quote, until the budget is full. It writes `pack.md` and `pack.jsonld`; the MCP resource `owler://<domain>/<visibility>` serves the same thing (87).
- **Graph walks.** `owler path A B` gives the shortest chain of facts with a quote for each step. `owler entity` takes predicate and class filters and a depth (85).
- **Question battery.** `questions.yaml` holds natural-language questions. `owler questions run` asks an agent, with or without the Owler MCP tools; `score` checks expected names and whether each quoted passage is verbatim in a stored source (94). On the golden set (one run, 10 questions): 9 of 10 correct with Owler, 5 of 10 without; 0.99 of Owler's citations were verbatim, against 0.87 (99).

## 3. The life of one candidate

A candidate is one fact that S0 rules or the S1 model propose after they read a chunk. An example is `ADR-7 supersedes ADR-3` with the quote "This decision supersedes ADR-3." The candidate is not true yet. This section follows one candidate from the chunk to the store or to the review queue.

![lifecycle](diagrams/lifecycle.svg)

Read the diagram from left to right. Each check asks one question. If the answer is no, the candidate goes to the proposals queue with a reason. The engine checks each candidate in this order:

1. **Schema.** The predicate and classes must exist. Keyed classes must have a key. Strict keys (`#12`, `ADR-7`, SHAs) must match their pattern.
2. **Modality.** The extractor labels each fact `factual`, `negated`, `hypothetical` or `counterfactual`. Only `factual` continues.
3. **Self loop.** A fact like `ADR-3 supersedes ADR-3` stops here.
4. **Quote.** The quote must exist in the chunk. Short quotes (under 8 characters) from S1 are refused.

Two more filters guard known errors of real prose. A relation whose quote only lists both names ("tools: a, b, c") is refused as `co_listed` (decision 58). A definition that is not shaped like one ("X is ...") is refused as `not_a_definition` (decision 71).

Then the engine matches the subject and the object to known entities by key, alias or vector. This step does not refuse a candidate.

5. **Gate.** Domain, range, enum and SHACL checks. A second value for a one-value predicate is a `conflict`.
6. **Support.** This check applies only to S1 facts, and only when a categorizer is set. The categorizer must give P(yes) of `support_min` or more that the quote states the fact (0.5 by default; a predicate may set its own).

A candidate that fails any check becomes a proposal. A candidate that passes all of them becomes an assertion with an evidence row. If the same fact is already stored, the engine adds only a new evidence row.
The order puts cheap checks first. The categorizer score is computed earlier, in one call for each chunk, but the engine compares it with the floor only at the end.

Two other paths end in the same queue:

- In discovery mode (`--discover`), the extractor may answer that no predicate or class fits. The candidate passes checks 2 to 4. Then it always stops as `schema_gap`.
- In review, a refused candidate that is correct in substance can be corrected (class, predicate, name or quote). The corrected fact goes through all six checks again. Its origin is `review`.

The quote check tries an exact match first, then a match with free whitespace, then a match where markdown emphasis (`*`, `_`, backticks) is optional. The stored quote is always the text of the source.

Two examples show why the checks exist:

- ADR-12 says an Auth proxy "would have depended on the MCP server, but it will not be built." The extractor labels this `counterfactual`. The modality check refuses it.
- A small model wrote `ADR-8 supersedes ADR-7` with a quote from another line. The quote check and the support check refuse it.

## 4. Onboarding new material

A schema that is written in advance misses what the material really says. An extractor with a fixed schema cannot report this. It puts each fact in the nearest category, and the gate refuses it. Owler therefore uses a discovery run first and strict runs after it.

![onboarding](diagrams/onboarding.svg)

| Mechanism | What it does | Why (decision) |
|---|---|---|
| `extends: [core]` | Use `Component`, `Concept`, `partOf`, `dependsOn` and `informs`. Add only the classes of the domain. | On real design documents, the refusals that were worth keeping needed only these items (45). |
| `s1: [p1, p2]` for each source | The prompt shows only those predicates and the classes that they use. | Each extra predicate costs recall on the others. On the golden ADRs, recall went from 0.841 to 0.873 (46). |
| `--discover` | The model may answer `other` with a relation, or `Other` with a kind. The report groups these answers into possible schema additions. | New categories come from evidence (47). |
| `s1_discoverer` | A stronger model for discovery only. With an agent, a note tells it to report every relation or kind that the schema lacks; the subject may be `Other` too. | It found nine times more candidates and invented no identifiers (48, 76, 77). |
| `blocks: true` | Parsers read Mermaid flowcharts and folder trees. The extractor does not see them. `arrows:` says what an arrow means. | Models read diagram code badly: they use node IDs as names and read list boxes as dependencies (49, 57). |
| `changelog: true` | A parser reads Keep a Changelog headings into `Release` facts. | A model invented issue numbers for changelog lines (56). |
| `map:` | Rows of tables and databases become facts with no model. | A table has its structure already (80). |
| Report and review | `owler report`, `ingest --report`, `review correct`, `review relabel`. | On real material, most refusals were correct in substance and wrong in form (43, 44). |

The first trial on a real project (design documents, no ADRs) showed this:

- Precision held. With the 4B extractor, no false fact went into the store.
- Yield did not hold. The extractor gave about one candidate for each ten chunks of prose. Of 125 refusals, 65 were correct in substance. A reviewer kept them by correction.
- A larger extractor found nine times more candidates and named the missing categories. But it read the names in one diagram box as 69 dependencies, and the support check passed them. The parsers now remove that input. Lists in prose are still a risk.

## 5. Time, proof and idempotence

- Each assertion has `valid_from`, `recorded_at` and `retracted_at`. A query with `as_of` shows what the store believed at that time.
- `owler verify` rereads the stored source and compares every quote with its anchor. A changed source byte makes this check fail.
- Ingest is idempotent. The same source, extractor version and prompt give the same result. An interrupted ingest resumes.
- IDs are time-sortable (ULID style). Each row has a `namespace`. These rules keep a later move to many machines possible. Distribution itself is not built.
- The store has a format number (now 3: aliases carry a language and a code flag) and ordered migrations. Read-only commands refuse an older store with exit 3 until `owler migrate` runs. A Parquet snapshot carries a manifest; `import-parquet` refuses a newer one and upgrades an older one (decision 67).
- A database read is a snapshot. Evidence points at the rows that were read, not at a database that changed since. Code evidence points at a pinned commit.
- Each ingest run records the source's origin. `owler drift` uses it to compare the store with the sources as they are now; re-ingesting catches up.

## 6. How people and agents use it

- **CLI.** Every command has `--json`. Exit codes: 0 ok, 1 error, 2 check failed, 3 missing dependency.
- **MCP.** Generic tools over stdio (search, entity with filters and depth, path, evidence with optional source context, lineage, SPARQL, locate, drift, competency questions, proposals, schema, stats, report, contradictions, check-graph), a `find_<class>` / `get_<class>` pair for each class of `schema.yaml`, and the context pack as a resource. The server is read-only and never loads the domain code. `owler mcp` with no store serves the whole workspace: `owler_ontologies` lists the ontologies, and each tool takes an `ontology` argument. Each call opens its store read-only and closes it, so the server does not block an ingest. `--allow-review` adds three review tools. `--visibility` and `--profile` serve an audience view.
- **Report and checks.** `owler report` (also `ingest --report` and the MCP tool `owler_report`). `owler check-graph` runs SHACL on the whole store; `--if-needed` skips when nothing changed. It also lists glossary classes with no glossary entry and short literals that name another entity. `owler verify` reads every quote again. `owler drift` compares with the sources as they are now. `owler contradictions` lists denied facts, facts that only a replaced document states, and one-value conflicts on either end. `owler locate` checks where entities live. `owler schema` shows every predicate with its inverse, cardinality and reason.
- **Dashboard.** `owler dashboard --out page.html` writes one read-only page: the graph, every quote verified again, the schema, refusals and checks. `--dashboard PATH` on a writing command refreshes it.
- **Setup.** `owler profile list|install`, `owler connections init|list --check`, `owler categorizer status|setup|stop`, `owler doctor`. `doctor` shows every threshold and where its value comes from.
- **From any folder.** Each ontology is a folder under `~/.owler/`, outside every project (decision 108). `-w NAME` opens it from any directory; `owler workspace list` shows them all. The model key and `models.yaml` come from `~/.config/owler/` or from the ontology itself. Owler reads only `OWLER_*` keys from a `.env` file.
- **Review.** `owler review list|show|accept|correct|relabel|reject|reject-all`. A reviewer may override a judgement (low support, non-factual, low triage confidence). A reviewer may not override a hard rule (bad quote, bad domain, conflict). A reviewer may correct a refused candidate (class, predicate, name or quote): the corrected fact passes every check again and is stored with origin `review`. A reviewer may rename an entity; the old name stays as an alias. Accepting a schema proposal does not edit `schema.yaml`. `owler consolidate` files cross-class merges as proposals and, with `--apply`, accepts them under the same rules.

![review](diagrams/review.svg)

## 7. The golden dataset (`examples/software-gold50`)

### 7.1 Why it exists

The first example set was too small to trust: 8 S1 facts, 6 issues, 19 questions. The second set, **software-gold50**, is the default for the demo, `smoke`, the tests and the evaluation. It ships inside the package, so `owler smoke` and `owler demo --offline` work after an install.
It describes a fictional software project: its tracker, its git log, its ADRs and, since 0.6.0, a team database.

### 7.2 What is in it

![gold anatomy](diagrams/gold-anatomy.svg)

| Item | Count | Note |
|---|---|---|
| Tracker records | 70 | 54 issues and 16 pull requests |
| Commits | 27 | including one commit that closes two issues |
| ADRs | 20 | statuses: accepted, superseded, proposed, rejected |
| Team database | 3 tables | 3 teams, 13 people (one without a team), 12 component owners |
| **S0 gold facts** | **367** | 322 from files (authoredBy, state, label, title, fixes, status) and 45 from the tables (name, memberOf, ledBy, ownedBy) |
| **S1 gold facts** | **71** | affects 31, dependsOn 27, supersedes 5, rejectsAlternative 8 (extracted in a pass of its own, decision 97) |
| **Triage labels** | **54** | every issue: bug 25, feature 17, question 12 |
| **Negatives** | **29** | S1: 20 (negated 10, counterfactual 4, hypothetical 3, decoy 3). S0: 9 |
| **Competency questions** | **30** | include `FILTER NOT EXISTS`, property paths (`dependsOn+`) and joins of table rows with ADR prose |
| **Agent questions** | **10** | `questions.yaml`: natural-language questions with expected and forbidden names (decision 94) |

### 7.3 What makes the data hard on purpose

- **Terse and long issues.** A one-word issue ("crash"), an issue with an empty body, and one that rambles.
- **Spanish.** ADR-22 is fully Spanish. Several issues mix Spanish and English. One negative is Spanish ("Si la hubiéramos adoptado ...").
- **Near-miss closing keywords.** `Refs #31`, `Towards #43`, "Relacionado con #49, pero no lo cierra", and "This does not fix #31".
- **Case and accents.** `Dave` and `dave` are one person. `@josé-núñez` is a valid handle.
- **Supersession in three styles.** Explicit ("supersedes ADR-7"), passive ("ADR-18 is replaced by this decision") and implicit ("Instead of the nightly job from ADR-19, ..."). Since decision 113, the extractor finds all three.
- **`dependsOn` in many words.** "depends on", "needs", "relies on", "requires", "waits for", "calls", "lives inside", and an ellipsis ("so does the Review queue").
- **Decoys.** "does not supersede", "would depend", "Had it been accepted, it would have superseded ADR-14", and "which was already left behind in ADR-3".

An **explicit** fact uses the predicate's own words. An **implicit** fact needs coreference ("It depends on ..."), a paraphrase, or a topic sentence ("We will use DuckDB for the Storage layer" gives `affects`).

### 7.4 How the gold is checked

![verification](diagrams/verification.svg)

`check_gold.py` runs the first three layers without any model server. A discard port is the model URL, so a stray model call fails at once.

1. **Static.** All YAML parses. Every class and predicate exists in `schema.yaml`. Every one of the 71 gold quotes and 29 negative quotes is verbatim inside exactly one chunk. `gold.yaml` and `s1_evidence.yaml` list the same facts in the same order.
2. **S0-only run.** The mappers run with S1 off. Result: S0 recall 1.0 on the file facts. The script also lists which negatives the mappers emit. It is a known gap that the closing-keyword mapper once emitted "does not fix #31"; the mapper now has a negation check.
3. **Oracle run.** S1 is replaced by the gold facts, plus the non-factual negatives with their true modality. The categorizer is replaced by the gold triage. Result: precision and recall 1.0, 30 of 30 questions, triage 1.0, 17 negatives routed to proposals. This proves the gold passes the gate and every question can be answered. It does not measure any model.
4. **Live audit.** With `--home <store>`, the script lists negatives that were wrongly accepted and gold facts that are missing, by predicate.

A leak test feeds every negative in as `factual`. Precision drops to 0.787 and questions cq15 and cq21 to cq24 fail. So the questions detect leaked negatives, not only missing facts.

### 7.5 How the metrics use the gold

| Metric | Computed as | Floor (`gold.yaml`) |
|---|---|---|
| Provenance | Share of evidence rows whose quote re-verifies against the stored source | 1.0 |
| Required fields | Share of entities with all required predicates (SHACL) | 1.0 |
| S0 recall | Gold S0 facts found in the store | 1.0 |
| S1 precision | Accepted S1 facts that are in the gold. A negative that gets accepted lowers this. | 0.90 |
| S1 recall | Gold S1 facts found | 0.80 |
| Categorizer AUC | How well P(yes) separates gold S1 candidates from the rest. Not measurable without a categorizer, or when no wrong candidate reaches it | 0.85 |
| Triage | Accuracy on the issues the model answered, and coverage (share answered) | 0.90 and 0.60 |
| CQ coverage | Share of the 30 questions with exactly the expected rows | 0.80 |
| Quarantined | Number of pending quarantine rows. A cap, not a floor. | max 90 |

The floors sit a little below the measured values. They guard against regressions. They are not quality claims.

### 7.6 What the current recording measured

Recorded on 2026-12-20 (decisions 96, 97 and 113), with one choice of models: Claude Haiku through the headless harness, the 4-bit Decision-2.0 categorizer, hashing embeddings. The offline replay repeats these numbers exactly.

| Metric | Value |
|---|---|
| S1 precision / recall | 1.00 / 0.958 over 71 facts (the 63 older facts: 60 found; `rejectsAlternative` 8 of 8; decision 113) |
| Negatives accepted | 0 of 20 |
| S0 recall | 1.00 on 367 facts, table rows included |
| Categorizer AUC | 0.944 (71 vs 1): it refused the one wrong candidate |
| Triage | 0.946 on the 37 of 54 issues it answered |
| CQ coverage | 28 of 30 (cq25: two issues triaged wrongly with confidence; cq28: `ADR-8 affects MCP server` refused as low support) |
| Provenance | 1.0 |

The extractor history on the same gold: Nemotron-3.5-Bolt-E4B (local, 4B) gave 0.949 / 0.889 and 22 of 25 questions. Haiku through subagents gave 1.00 / 0.825. Haiku through the harness gave 1.00 / 0.937 in one live run and 1.00 / 0.889 in the first recording. With section context and clearer predicate descriptions (decision 113) the recording reached 1.00 / 0.958. On the golden set the models are close. On real prose they are not: precision 0.97 for Haiku against 0.28 for Nemotron (decision 74). One run each; run-to-run noise is a few facts.

### 7.7 The replay cache

`s1_cache.jsonl` stores every extractor answer and every categorizer answer, keyed by a hash of model, prompt, schema and input. `recorded-with.yaml` names the models that recorded it.
`owler demo --offline`, `owler smoke` and the tests read it. They repeat the live run exactly. A new model or a new prompt needs a new recording: `owler smoke --record` asks the agent harness for the missing answers.
The output schema lists only the classes in scope (decision 80). So a class that the extractor never uses, for example one filled from tables, does not change the keys.

### 7.8 Known limits of the gold

- One annotator and a closed world. There is no agreement score. Some labels are debatable: the triage of #57 and #14, `ADR-8 affects MCP server`, and `Review queue dependsOn Write lock`.
- Only ADRs are S1 sources. Hypothetical text in issue bodies is never extracted; it only tests triage.
- The team database is small and clean. It tests the map and the joins, not messy real tables.
- Triage has 12 `question` items. Per-class error bars are wide.
- Decoy negatives are not scored on their own. They only lower precision when accepted.
- The data is fictional and small. A good score here does not predict a score on a real repository.

## 8. Tests

The suite has 218 tests and runs offline in under a minute. A second fixture, `examples/operations-mini` (runbooks, roles, rules, systems; S0 only), covers the operations pack: 50 gold facts and 6 competency questions. The golden store is built once per run; a test that writes takes a copy. Parsers and filters are tested as functions; end-to-end assertions go on the golden store.

- The pipeline meets the floors in `gold.yaml`, and ten bad candidates are all refused.
- The CLI keeps its JSON and exit codes. A Parquet snapshot restores a store that verifies. A tampered source is detected. Older stores and snapshots migrate.
- The MCP server works over stdio. Review tools exist only with `--allow-review`. Readers run with a `mappers.py` that raises on import.
- The review loop: accept, correct, relabel, refuse a hard rule, merge, bulk reject. The dashboard is read-only and every fact on it links to a verified quote.
- Ingest robustness: re-ingest is idempotent, an interrupted ingest resumes.
- Agent mode: prompts, answers and replay; the harness with a fake CLI; discovery notes.
- Tables: a row becomes facts with verbatim quotes; empty columns are skipped; a wrong map is refused; SQLite is read-only; snapshots are canonical; the same rows are `unchanged` and new rows are a new source.
- Operating models and upkeep: verb cardinality on both ends, pack merging, ordered steps, glossaries with language and code aliases, authored entries against extraction, code at a pinned commit, drift, locations, consolidate, Ossie files.
- Views: an audience view leaks no internal name, quote or source through any served tool or a full SPARQL dump; the context pack keeps its budget; paths and filtered neighbourhoods.
- Profiles: every shipped profile loads; `profile install` refuses to overwrite; `categorizer setup` never runs model code without `--trust-remote-code`; an ontology's own profile wins over the user's.
- Rendered files and buckets: a hand-written PDF, minimal Office packages, an email and an mbox, SRT and WebVTT are built in the test and rendered twice to the same text; OCR runs when `tesseract` is installed; a fake bucket covers listing, ingest, re-ingest and drift. A live MinIO test runs when `OWLER_TEST_S3_ENDPOINT` is set.
- Workspace: names, import, locks, and one MCP server over many ontologies.
- One live test (`OWLER_E2E_LIVE=1 uv run pytest -m live`) runs `doctor` and a full live demo.

A pre-commit hook runs ruff and the offline tests. CI runs the same on Linux for each push to `main` and each pull request.

## 9. How to run it

```
uv tool install git+https://github.com/cbonilla20/owler.git@v0.7.0
owler smoke                              # offline: the bundled golden domain, all checks
owler demo --offline                     # builds ~/.owler/demo: files and the team database
owler profile install claude-agent       # Haiku through claude -p; your documents go to Anthropic
owler doctor

# new material, in its own ontology (~/.owler/mine)
owler -w mine init --domain ~/domains/mine        # schema.yaml with extends: [core]
owler -w mine ingest docs --kind doc --discover --report discover.md
owler -w mine ingest docs --kind doc --glob '*.md' --report report.md
owler -w mine review correct <id> --predicate partOf --note "containment"
owler -w mine check-graph --if-needed
owler workspace list

# PDFs, Office files, email, recordings, buckets
owler ingest inbox/                      # no --kind: route: globs, then the file type
owler ingest s3://notes/docs/ --kind notes --glob '**/*.md'

# tables and databases
owler connections init                   # then edit ~/.config/owler/connections.yaml
owler connections list --check
owler ingest-db team_db

# code, curation and upkeep
owler ingest-git ~/src/app --files 'src/**/*.py' --kind code --commit main
owler map draft --from model.ossie.yaml --out draft.yaml
owler consolidate --apply                # spelling variants, cross-class names, merge proposals
owler drift                              # what changed in the sources since ingest

# look at it
owler entity ADR-7
owler path ADR-10 @erin
owler search "which storage did we choose"
owler cq
owler pack --max-tokens 8000             # pack.md + pack.jsonld for an agent
owler mcp --visibility customer          # an audience view over MCP
owler dashboard --out /tmp/owler.html --open
owler categorizer setup --trust-remote-code    # optional: MLX on Apple Silicon, PyTorch elsewhere
```

To use the MCP server in Claude Code, read `docs/mcp-testing.md`.

## 10. Open items

- Precision on real prose: 0.97 with Haiku on the first trial; 0.86 strict and 0.915 lenient on the blind re-run of the second trial (one run, one labeller). Headings taken as entities and class or predicate slips are the main errors. 79 names still sit under two classes, mostly glossary terms.
- Three implicit `affects` facts of the golden set are still missed: ADR-13 -> Gate is never extracted, ADR-8 -> MCP server is refused as low support (only the title states it), and ADR-23 -> Mapper registry varies from run to run (decision 113).
- Rendered files: tables inside PDFs come out as plain text, there are no bounding boxes, a picture or a chart without data is not read, and email attachments are not sources of their own. Buckets are tested against MinIO, not against AWS S3.
- Postgres and MySQL connections are built but not tested against a server. `map draft --from-db` reads SQLite and DuckDB catalogs only. Free-text columns do not go to S1 yet.
- A re-ingested source keeps the facts of its older version until a reviewer retracts them. `drift` lists them; it does not retract them.
- The context pack estimates tokens as characters / 4; it loads no tokenizer.
- One diagram arrow can mean a dependency, a data flow or a sequence. `arrows:` makes the meaning explicit, but the default is still `dependsOn`.
- Search is brute force. DuckDB `vss` and `fts` are the next step for large stores.
- Mapper code runs without a sandbox.

The full list is in `docs/open-questions.md` and `docs/roadmap.md`. Every decision is in `docs/decisions.md`.

## 11. Ideas the design rests on

Each row is a technique the code uses, the decision that chose it, and the file that holds it.

| Idea | What it means in Owler | Decision | Where |
|---|---|---|---|
| **A model proposes, a rule decides** | Models only emit candidates. A deterministic gate is the only writer. A wrong model answer becomes a proposal, not a fact. | rule 1, 6 | engine.py `commit` |
| **Rules before models** | Structured records go through plain Python mappers or table maps (S0). The extractor (S1) reads only prose. | D2, 7, 33, 80 | `mappers.py`, `tables.py`, `s1.py` |
| **Declarative mapping** | A `map:` turns rows into facts, in the spirit of R2RML but in YAML: templates over columns, links by key or label. | 80 | `tables.py` |
| **Snapshot evidence** | A database read is stored as canonical JSONL by hash. Facts point at what was read; the same rows are a no-op. | 81 | `connections.py`, `sources.py` |
| **The agent answers, the engine decides** | A coding agent is only a source of answers to fixed prompts. Its answers pass a JSON schema, then the same filters and gate as any model. | 74, 78 | `agent.py`, `harness.py` |
| **Headless and parallel** | One tool-less `claude -p` call per batch, eight at a time, logged with tokens and cost; retries, then a clean stop that keeps what was answered. | 78 | `harness.py` |
| **Closed-world checks, not reasoning** | SHACL shapes check what must be present or allowed. No OWL-DL reasoner; only subclass triples are added. | D3, 8 | `schema.py`, `s2.py` |
| **Delta validation** | Each candidate is checked with its 1-hop neighbours only, not the whole graph, so one insert costs the same at any store size. | 6 | `s2.py` |
| **Evidence per fact** | Every assertion keeps a verbatim quote, its anchor in the source and a hash of the text around it. `owler verify` rereads the source. | 6, rule 3 | `evidence` table, `sources.py` |
| **Two time axes** | `valid_from` says when a fact was true; `recorded_at` and `retracted_at` say when the store believed it. `as_of` replays the past. Nothing is overwritten. | data model | `db.py`, `query.py` |
| **Modality** | The extractor labels each fact factual, negated, hypothetical or counterfactual. Only factual facts continue. | 23 | `pipeline.py` |
| **Support as a yes/no question** | A classifier answers "does this text state that X?". Its P(yes) is used as a rank with a floor, never as a calibrated probability. | 15, 16, 18 | `categorizer.py` |
| **Entity-resolution cascade** | Exact key, then normalised alias, then embedding similarity: auto-merge at 0.95 or more when the alias words also overlap, a merge proposal from 0.80, a new entity below. | 9 | `align.py` |
| **Quarantine, never delete** | Each refused candidate keeps one reason and its quote. A reviewer can override a judgement but not a hard rule. | 24, 29 | `pipeline.py`, `review.py` |
| **Propose-only schema** | Unknown predicates and classes become schema proposals. A person edits `schema.yaml`. The competency questions measure whether the store still answers what it must; they are not re-run automatically when a proposal is accepted. | D4, 11 | `cqs.yaml`, `evaluate.py` |
| **Content addressing and idempotence** | Sources are stored by SHA-256. The same input, extractor and prompt give the same result; an interrupted ingest resumes. | 4, 12 | `sources.py`, `engine.py` |
| **Roles, not models** | Code asks for a role (extractor, embedder, categorizer). `models.yaml` binds it to an engine from a fixed list. | 22 | `roles.py` |
| **Record and replay** | Model answers are cached by a hash of model, prompt, schema and input. Tests replay them offline and stay deterministic. The prompt shows only the classes in scope, so unrelated schema changes do not move the keys. | 13, 25, 80 | `llm_cache`, `s1_cache.jsonl` |
| **Readers never run domain code** | `Store` opens the database for reading; only the write `Engine` loads `mappers.py` and models. | 65 | `store.py`, `engine.py` |
| **Versioned contracts** | SemVer on the CLI, MCP, domain files, profiles, store format and snapshots; ordered migrations; a changelog that Owler can ingest. | 67, 68 | `db.py`, `docs/versioning.md` |
| **Optional checks, explicit** | Without a categorizer, support and triage are skipped and reported as not measurable, never as passed. | 78, 82 | `evaluate.py`, `doctor.py` |
| **Packs, not one big schema** | Operating-model, glossary, location and semantic-layer vocabularies ship as packs. A domain extends them; a redefined verb keeps both readings; `Thing` keeps a pack generic. | 84, 100, 101 | `schemas/*.yaml`, `schema.py` |
| **Cardinality as a shape** | A verb's cardinality on both ends compiles to SHACL, so it is enforced, not only documented. | 83 | `schema.py`, `s2.py` |
| **Parsers for structure in prose** | Numbered procedures, glossaries and Ossie files are read by rules, like changelogs. Order and names come out exact. | 84, 90, 95 | `steps.py`, `glossary.py`, `ossie.py` |
| **Curated beats extracted** | Authored entries win on one-value predicates; the replaced fact goes to review, not away. | 91 | `engine.py` |
| **Pinned evidence, live drift** | Evidence is pinned (stored bytes, row snapshot, commit). Drift compares with the source as it is now and reports; it does not rewrite. | 88, 89 | `drift.py`, `sources.py` |
| **A view cannot leak what it does not hold** | An audience view is a separate copy with only visible rows, not a filter in each tool. | 86 | `audience.py` |
| **Render once, on record** | A file that is not text becomes a text rendition by a pinned converter. Every later rule runs on that text; the original and the converter are kept. | 111 | `media.py`, `engine.py` |
| **Copy, then verify offline** | An object read from a bucket is copied into the store, so its evidence re-verifies without the bucket. | 112 | `blobs.py` |
| **Ontologies outside projects** | Each ontology is a folder in one workspace, named by the folder, with its own domain and optional models profile. | 108, 110 | `workspace.py` |
| **Rules before the classifier, the classifier only when sure** | Merges are decided by name rules first; the categorizer decides only open pairs, and only at P >= 0.95 or <= 0.30. The rest waits for review. | 106 | `sameness.py`, `consolidate.py` |
| **Gold with negatives** | The gold set lists facts that must exist and look-alikes that must not. An oracle run proves the gold itself passes the gate. | gold | `examples/software-gold50` |

## 12. References

Each item below is tied to a decision. All were checked on 2026-11-08: the page or abstract exists and says what the row claims. "Checked" does not mean that the full paper was read. The full list, with notes, is in `docs/references.md`.

**Standards**

| Item | Decision | Use in Owler |
|---|---|---|
| W3C SHACL Recommendation | 6, 8 | **Used.** `pyshacl` checks each candidate and its 1-hop neighbours. |
| RDF / RDFS (`rdflib`) | 5, D3 | **Used.** Graph projection for SPARQL. Subclass triples go into every delta. |
| W3C PROV-O, schema.org, Dublin Core | D6, 38 | **Used in the SPARQL view.** `same_as` in `schema.yaml` adds `dcterms:`, `prov:` and `schema:` terms. Each fact is a `prov:Entity` derived from its evidence, which is quoted from its source. The store keeps its own terms. |
| W3C R2RML / Direct Mapping | 7, 80 | **Idea used, standard not.** S0 mappers are Python functions; the `map:` block borrows R2RML's templates and links in YAML, without its vocabulary. |

**Papers**

| Item | Decision | What it supports |
|---|---|---|
| Burr: A Benchmark for Ontology Learning from Relational Databases (Laskowski et al., ACM PACMMOD 3(6), 2025) | D2, 7 | LLM methods score below rule-based ones on structured data. So rules come first and the model reads only prose. |
| Ontology-Guided Knowledge Graph Construction from Structured Metadata and Climate Science Publications (Acharya et al., AACL-IJCNLP 2026) | 6, 18 | The closest published analogue: triples with textual evidence, then ontology checks. They use an LLM as verifier. Owler uses SHACL, and a model only for the support check. |
| CQ4OE benchmark (Ontology Engineering Group, UPM) | D4, CQ metric | Scores competency-question coverage. It scores a generated ontology. Owler checks that the store answers each question. |
| Bench4KE (Ciancarini et al., ESWC 2026) | CQ metric | Benchmark for automatic question generation. It matters only if Owler generates questions. Today the 30 questions are hand-written. |
| WiseOWL (Dalal et al., arXiv 2604.12025) | D6 | Scores one ontology to help choose it for reuse. It does not measure reuse. The link to D6 is weak. |
| Analysis of Ontology Quality Dimensions, Criteria and Metrics (Wilson et al., ICCSA 2021) | none | Survey of structural metrics. Not adopted. |

**Reference systems**

| Item | Decision | What it shows |
|---|---|---|
| AWS Context Ontology Accelerator (Apache-2.0) | 9, D4 | Match thresholds 0.95 (exact) and 0.80 (high confidence). Every induced change is a pending proposal. Owler uses the same cut points. Its `bridge_to_tables` strategy also links documents and tables, but at schema level. Owler stores single facts with a quote, an anchor and time columns. |
| NVIDIA Auto Ontology (Apache-2.0) | 10 | Read-only MCP tools such as `check_answerable`. Tabular data only. No document extraction. |

Two corrections came from the check. The gate paper first cited (EMNLP 2026 main 595) is a different paper about biomedical retrieval, so it is not cited. The claim "AWS does not link documents and tables" was false, so the claim is now narrower.

