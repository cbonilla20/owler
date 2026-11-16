# Owler: technical explanation

> Style: about 80% of ASD-STE100 (short sentences, active voice, one term for one concept). Proper technical names stay as they are.
> Scope: the engine, how to run it, and the golden dataset. Updated for Owler 0.6.0 (decisions 1 to 82).
> Numbers are from runs between 2026-11-08 and 2026-11-16 on one Apple M4 Max. The datasets are small. Read each metric with that in mind.

## Terms used in this document

| Term | Meaning |
|---|---|
| **Source** | A raw input: a file (issues JSON, git log, ADR markdown, CSV) or the rows of a database query. Stored by its SHA-256 hash. |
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
| **Connections profile** | `connections.yaml`: where the databases are. The user owns it, like `models.yaml`. |
| **Snapshot** | The rows that one database read returned, stored as canonical JSONL. Evidence points at it. |
| **Store format** | The version of the DuckDB layout (now 2). Older stores are migrated, newer ones are refused. |

## 1. Purpose

Owler is an **ontology engine and harness**. It pairs a coding agent with a deterministic engine. Together they turn raw project artifacts into an evidence-grounded knowledge graph, without semantic drift.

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

Ingest first stores each source by its SHA-256 hash and splits it into chunks. The S0 mappers read structured records. Table maps turn rows from CSV, JSON or a database into facts. S0 parsers read the Mermaid flowcharts, folder trees and changelogs in documents. The S1 extractor reads the prose of documents only. It sees only the predicates that its source lists. Both emit candidates. Every candidate takes the same write path to the fact store. Refused candidates go to the proposals queue. When a reviewer accepts a proposal, the engine runs every check again.

![architecture](diagrams/architecture.svg)

| Part | Job | Where |
|---|---|---|
| Source store | Keep raw bytes by SHA-256 and split them into chunks with locators. `owler verify` reads it again. | `sources.py` |
| S0 mappers | Read structured records and emit candidates. No model. | `<domain>/mappers.py` |
| Table maps | A `map:` in `schema.yaml` turns each row of a `csv`, `json` or `sql` source into facts. The quote of a fact is the row's `"column": value` pair. | `tables.py` |
| Connections | Read a database read-only (SQLite, DuckDB; Postgres and MySQL through DuckDB). Store the rows as a sorted JSONL snapshot. | `connections.py` |
| Changelog parser | Read Keep a Changelog headings and bullets into `Release` facts. | `changelog.py` |
| Block parsers | With `blocks: true`: a Mermaid arrow becomes `dependsOn`; a subgraph, a list box or a folder level becomes `partOf`. The labels are the names. The extractor does not see these blocks. | `blocks.py` |
| S1 extractor | Ask the `s1_extractor` role through a JSON schema. Label each fact with a `modality`. Run only on source kinds with `s1` set. A list there limits the prompt to those predicates and to the classes that they use. `--discover` uses the `s1_discoverer` role. Cache each answer for replay. | `s1.py`, `llm.py` |
| Agent harness | For an `agent` engine: collect the prompts with no cached answer, write them in batches, call a coding agent headlessly for each batch in parallel, validate every answer, and load the cache. | `harness.py`, `agent.py` |
| Engine | Run ingest for each chunk. Run the commit path for each candidate. | `engine.py` |
| Pre-checks | Schema check, then the filter chain (modality, self loop, quote, co-listed names, definition shape). Each refusal has one reason. | `engine.py`, `pipeline.py` |
| Entity matching | Find the existing entity for a name: key, alias, then embedding. A near match becomes a merge proposal. | `align.py`, `embed.py` |
| Gate (S2) | Check classes, ranges, enums, and SHACL shapes on the delta. | `s2.py`, `schema.py` |
| Categorizer | Optional. Give P(yes) that a quote states an S1 fact. Give triage labels for S0 records. `owler categorizer setup` starts a local one. | `categorizer.py`, `categorizer_setup.py` |
| Thresholds | One resolver for every threshold, with its source: models profile, store config, environment, or `schema.yaml` per predicate. | `thresholds.py` |
| Fact store | One DuckDB file: entities, assertions, evidence, proposals, runs and the LLM cache. A versioned format with migrations. Parquet with a manifest is the export format. | `db.py`, `store.py` |
| Schema | A domain's `schema.yaml` extends Owler's core (`Component`, `Concept`, `partOf`, `dependsOn`, `informs`). The domain's own definitions win. | `schema.py`, `schemas/core.yaml` |
| Review | List, accept, correct or reject proposals. Rename entities. Accept and correct run the commit path again. | `review.py`, `review_cli.py` |
| Report | After ingest: accepted facts with quotes, refusals by reason, hints, and possible schema additions from discovery. | `report.py` |
| Surfaces | CLI, MCP server (read-only by default), SPARQL over an RDF view built on demand (with PROV-O and Dublin Core terms), competency questions, a full-graph SHACL check, contradictions. | `cli.py`, `mcp_server.py`, `query.py`, `contradictions.py` |
| Dashboard | One self-contained, read-only HTML page: the graph, every quote verified again, the schema, refusals and checks. It refreshes after each write. | `dashboard.py` |
| Roles | `models.yaml` binds roles (extractor, discoverer, embedder, categorizer) to engines. Readers open the store without the domain code or any model. | `roles.py`, `config.py`, `store.py` |

The categorizer scores all S1 facts of a chunk in one call, before the checks. The support check compares this score with the floor at the end. Without a categorizer, the support check and triage are skipped and reported as skipped.

The code is about 7,400 lines of Python 3.12 in 38 modules.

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

| Role | Contract | Default in the shipped profiles |
|---|---|---|
| `s1_extractor` | A chat endpoint that follows a JSON schema, or an `agent` engine whose answers pass the same schema | Claude Haiku through `claude -p` (decision 75). Local models (Nemotron, Qwen, Spark) stay as options |
| `s1_discoverer` | The same contract. Only `ingest --discover` uses it, and its output goes to review only | Claude Haiku. Without it, `s1_extractor` is used |
| `embedder` | OpenAI-compatible embeddings endpoint, or `hash` | embeddinggemma-2 (768 dimensions) on the tested machine; `hash` in `claude-agent` |
| `categorizer` | Yes/no and choice answers with a probability for each option | Optional. Decision-2.0-Sol-2B 4-bit MLX behind an HTTP runner, or none |
| Store | One file with ACID writes and vector columns | DuckDB, with Parquet export |

The engine knows roles, not model names. Three profiles ship with Owler: `claude-agent` (no server), `openai-compatible` (a template for any server) and `m4-omlx` (the tested machine). `owler profile install NAME` copies one to `~/.config/owler/models.yaml`. A key is sent only to loopback hosts unless a flag allows more.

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
- The store has a format number (now 2) and ordered migrations. Read-only commands refuse an older store with exit 3 until `owler migrate` runs. A Parquet snapshot carries a manifest; `import-parquet` refuses a newer one and upgrades an older one (decision 67).
- A database read is a snapshot. Evidence points at the rows that were read, not at a database that changed since.

## 6. How people and agents use it

- **CLI.** Every command has `--json`. Exit codes: 0 ok, 1 error, 2 check failed, 3 missing dependency.
- **MCP.** Generic tools over stdio (search, entity, evidence with optional source context, lineage, SPARQL, competency questions, proposals, schema, stats, report, contradictions, check-graph) and a `find_<class>` / `get_<class>` pair for each class of `schema.yaml`. The server is read-only and never loads the domain code. `--allow-review` adds three review tools.
- **Report and checks.** `owler report` (also `ingest --report` and the MCP tool `owler_report`). `owler check-graph` runs SHACL on the whole store; `--if-needed` skips when nothing changed. `owler verify` reads every quote again. `owler contradictions` lists denied facts, facts that only a replaced document states, and one-value conflicts.
- **Dashboard.** `owler dashboard --out page.html` writes one read-only page: the graph, every quote verified again, the schema, refusals and checks. `--dashboard PATH` on a writing command refreshes it.
- **Setup.** `owler profile list|install`, `owler connections init|list --check`, `owler categorizer status|setup|stop`, `owler doctor`. `doctor` shows every threshold and where its value comes from.
- **From any folder.** The store and the domain come from the project that you are in. The model key and `models.yaml` come from `~/.config/owler/`. Owler reads only `OWLER_*` keys from a `.env` file.
- **Review.** `owler review list|show|accept|correct|relabel|reject|reject-all`. A reviewer may override a judgement (low support, non-factual, low triage confidence). A reviewer may not override a hard rule (bad quote, bad domain, conflict). A reviewer may correct a refused candidate (class, predicate, name or quote): the corrected fact passes every check again and is stored with origin `review`. A reviewer may rename an entity; the old name stays as an alias. Accepting a schema proposal does not edit `schema.yaml`.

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
| **S1 gold facts** | **63** | affects 31, dependsOn 27, supersedes 5. 39 explicit, 24 implicit |
| **Triage labels** | **54** | every issue: bug 25, feature 17, question 12 |
| **Negatives** | **29** | S1: 20 (negated 10, counterfactual 4, hypothetical 3, decoy 3). S0: 9 |
| **Competency questions** | **29** | include `FILTER NOT EXISTS`, property paths (`dependsOn+`) and joins of table rows with ADR prose |

### 7.3 What makes the data hard on purpose

- **Terse and long issues.** A one-word issue ("crash"), an issue with an empty body, and one that rambles.
- **Spanish.** ADR-22 is fully Spanish. Several issues mix Spanish and English. One negative is Spanish ("Si la hubiéramos adoptado ...").
- **Near-miss closing keywords.** `Refs #31`, `Towards #43`, "Relacionado con #49, pero no lo cierra", and "This does not fix #31".
- **Case and accents.** `Dave` and `dave` are one person. `@josé-núñez` is a valid handle.
- **Supersession in three styles.** Explicit ("supersedes ADR-7"), passive ("ADR-18 is replaced by this decision") and implicit ("Instead of the nightly job from ADR-19, ...").
- **`dependsOn` in many words.** "depends on", "needs", "relies on", "requires", "waits for", "calls", "lives inside", and an ellipsis ("so does the Review queue").
- **Decoys.** "does not supersede", "would depend", "Had it been accepted, it would have superseded ADR-14", and "which was already left behind in ADR-3".

An **explicit** fact uses the predicate's own words. An **implicit** fact needs coreference ("It depends on ..."), a paraphrase, or a topic sentence ("We will use DuckDB for the Storage layer" gives `affects`).

### 7.4 How the gold is checked

![verification](diagrams/verification.svg)

`check_gold.py` runs the first three layers without any model server. A discard port is the model URL, so a stray model call fails at once.

1. **Static.** All YAML parses. Every class and predicate exists in `schema.yaml`. Every one of the 63 gold quotes and 29 negative quotes is verbatim inside exactly one chunk. `gold.yaml` and `s1_evidence.yaml` list the same facts in the same order.
2. **S0-only run.** The mappers run with S1 off. Result: S0 recall 1.0 on the file facts. The script also lists which negatives the mappers emit. It is a known gap that the closing-keyword mapper once emitted "does not fix #31"; the mapper now has a negation check.
3. **Oracle run.** S1 is replaced by the gold facts, plus the non-factual negatives with their true modality. The categorizer is replaced by the gold triage. Result: precision and recall 1.0, 25 of 25 questions, triage 1.0, 17 negatives routed to proposals. This proves the gold passes the gate and every question can be answered. It does not measure any model.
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
| CQ coverage | Share of the 29 questions with exactly the expected rows | 0.80 |
| Quarantined | Number of pending quarantine rows. A cap, not a floor. | max 90 |

The floors sit a little below the measured values. They guard against regressions. They are not quality claims.

### 7.6 What the current recording measured

Recorded on 2026-11-16: Claude Haiku through the headless harness, the 4-bit Decision-2.0 categorizer, hashing embeddings. The offline replay repeats these numbers exactly.

| Metric | Value |
|---|---|
| S1 precision / recall | 1.00 / 0.889 (56 of 63) |
| Negatives accepted | 0 of 20 |
| S0 recall | 1.00 on 367 facts, table rows included |
| Categorizer AUC | not measurable: no wrong S1 candidate reached the support check (57 vs 0) |
| Triage | 0.946 on the 37 of 54 issues it answered |
| CQ coverage | 24 of 29 |
| Provenance | 1.0 |

The extractor history on the same gold: Nemotron-3.5-Bolt-E4B (local, 4B) gave 0.949 / 0.889 and 22 of 25 questions. Haiku through subagents gave 1.00 / 0.825. Haiku through the harness gave 1.00 / 0.937 in one live run and 1.00 / 0.889 in the recording. On the golden set the models are close. On real prose they are not: precision 0.97 for Haiku against 0.28 for Nemotron (decision 74). One run each; run-to-run noise is a few facts.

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

The suite has 93 tests and runs in about 20 seconds offline. The golden store is built once per run; a test that writes takes a copy. Parsers and filters are tested as functions; end-to-end assertions go on the golden store.

- The pipeline meets the floors in `gold.yaml`, and ten bad candidates are all refused.
- The CLI keeps its JSON and exit codes. A Parquet snapshot restores a store that verifies. A tampered source is detected. Older stores and snapshots migrate.
- The MCP server works over stdio. Review tools exist only with `--allow-review`. Readers run with a `mappers.py` that raises on import.
- The review loop: accept, correct, relabel, refuse a hard rule, merge, bulk reject. The dashboard is read-only and every fact on it links to a verified quote.
- Ingest robustness: re-ingest is idempotent, an interrupted ingest resumes.
- Agent mode: prompts, answers and replay; the harness with a fake CLI; discovery notes.
- Tables: a row becomes facts with verbatim quotes; empty columns are skipped; a wrong map is refused; SQLite is read-only; snapshots are canonical; the same rows are `unchanged` and new rows are a new source.
- Profiles: every shipped profile loads; `profile install` refuses to overwrite; `categorizer setup` never runs model code without `--trust-remote-code`.
- One live test (`OWLER_E2E_LIVE=1 uv run pytest -m live`) runs `doctor` and a full live demo.

A pre-commit hook runs ruff and the offline tests. CI runs the same on Linux for each push to `main`.

## 9. How to run it

```
uv tool install git+ssh://git@github.com/cbonilla20/owler.git@v0.6.0   # or the wheel file
owler smoke                              # offline: the bundled golden domain, all checks
owler demo --offline                     # builds ./.owler/demo: files and the team database
owler profile install claude-agent       # Haiku through claude -p; your documents go to Anthropic
owler doctor

# new material, in a scratch store
owler init --domain ~/domains/mine       # schema.yaml with extends: [core]
owler ingest docs --kind doc --discover --report discover.md
owler ingest docs --kind doc --glob '*.md' --report report.md
owler review correct <id> --predicate partOf --note "containment"
owler check-graph --if-needed

# tables and databases
owler connections init                   # then edit ~/.config/owler/connections.yaml
owler connections list --check
owler ingest-db team_db

# look at it
owler entity ADR-7
owler search "which storage did we choose"
owler cq
owler dashboard --out /tmp/owler.html --open
owler categorizer setup --trust-remote-code    # optional, Apple Silicon
```

To use the MCP server in Claude Code, read `docs/mcp-testing.md`.

## 10. Open items

- Precision on real prose is 0.97 with Haiku on the first trial. A blind run of the second trial with Haiku is the next measurement.
- Some `dependsOn` wordings are still missed ("waits for", "calls"). Verb synonyms in the prompt need a new recording.
- Postgres and MySQL connections are built but not tested against a server.
- A map is written by hand. Drafting it from a database catalog (tables, foreign keys) is the next step for structured sources. Free-text columns do not go to S1 yet.
- A re-ingested source keeps the facts of its older version until a reviewer retracts them.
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
| Bench4KE (Ciancarini et al., ESWC 2026) | CQ metric | Benchmark for automatic question generation. It matters only if Owler generates questions. Today the 25 questions are hand-written. |
| WiseOWL (Dalal et al., arXiv 2604.12025) | D6 | Scores one ontology to help choose it for reuse. It does not measure reuse. The link to D6 is weak. |
| Analysis of Ontology Quality Dimensions, Criteria and Metrics (Wilson et al., ICCSA 2021) | none | Survey of structural metrics. Not adopted. |

**Reference systems**

| Item | Decision | What it shows |
|---|---|---|
| AWS Context Ontology Accelerator (Apache-2.0) | 9, D4 | Match thresholds 0.95 (exact) and 0.80 (high confidence). Every induced change is a pending proposal. Owler uses the same cut points. Its `bridge_to_tables` strategy also links documents and tables, but at schema level. Owler stores single facts with a quote, an anchor and time columns. |
| NVIDIA Auto Ontology (Apache-2.0) | 10 | Read-only MCP tools such as `check_answerable`. Tabular data only. No document extraction. |

Two corrections came from the check. The gate paper first cited (EMNLP 2026 main 595) is a different paper about biomedical retrieval, so it is not cited. The claim "AWS does not link documents and tables" was false, so the claim is now narrower.

