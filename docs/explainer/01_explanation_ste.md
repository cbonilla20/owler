# Owler: technical explanation

> Style: about 80% of ASD-STE100 (short sentences, active voice, one term for one concept). Proper technical names stay as they are.
> Scope: the engine, how to run it, and the golden dataset.
> Numbers are from runs on 2026-11-08 on one Apple M4 Max (36 GB). The datasets are small. Read each metric with that in mind.

## Terms used in this document

| Term | Meaning |
|---|---|
| **Source** | A raw input file (issues JSON, git log, ADR markdown). Stored by its SHA-256 hash. |
| **Chunk** | A part of a source (one record, one commit, one markdown section). Facts point at chunks. |
| **Candidate** | A fact that someone proposes: subject, predicate, object, quote. It is not yet true. |
| **Assertion** | A candidate that passed every check. It has time columns and at least one evidence row. |
| **Evidence** | A verbatim quote, its place in the source (anchor), and a hash of the text around it. |
| **S0** | Deterministic mappers. Python functions, no model. |
| **S1** | The LLM extractor. It reads prose and proposes candidates. |
| **Categorizer** | Decision-2.0-Sol-2B. A classifier that gives probabilities. It scores, it never writes facts. |
| **Gate (S2)** | The structural check plus SHACL validation on the new candidate and its 1-hop neighbours. |
| **Proposal** | A refused or uncertain item kept for review: quarantined fact, merge suggestion, schema suggestion. |
| **Domain** | A folder with `schema.yaml`, `mappers.py` and optional gold files. The engine itself has no domain knowledge. |
| **Gold set** | Facts and labels that a correct run must produce. Written by hand. |
| **Negative** | A statement that looks like a fact but must not become one. |
| **CQ** | Competency question: a SPARQL query with an expected answer. |
| **Oracle run** | A run where S1 and the categorizer are replaced by the gold answers. |
| **Replay cache** | Recorded model answers (`s1_cache.jsonl`). It makes offline runs repeat a live run. |
| **Floor** | The lowest metric value that a run may have before a test fails. |

## 1. Purpose

Owler is an **ontology engine and harness**. It pairs a coding agent with a deterministic engine. Together they turn raw project artifacts into an evidence-grounded knowledge graph, without semantic drift.

The work is shared. The agent drafts the schema and the mappers. The engine ingests the data, validates each fact and stores it. Developers and AI agents then query the graph through a CLI or an MCP server. Every answer is anchored to a verifiable, verbatim quote from the source.

Owler has four layers:

| Layer | What it is |
|---|---|
| **Harness** | CLI (`--json`), MCP server, review loop, `doctor`, `models.yaml`, tests |
| **Engine** | S0 mappers, S1 extraction, filter chain, alignment, gate, DuckDB store |
| **Domain** | A folder with `schema.yaml` and `mappers.py`. The engine has no domain knowledge |
| **Test assets** | The golden dataset that measures the other layers (section 6) |

Three rules shape the design:

1. **A model proposes. A deterministic gate decides.** The LLM never writes to the store directly.
2. **Unknowns do not change the schema.** Anything the schema cannot hold goes to a proposal queue.
3. **Humans and agents use one surface.** The CLI (`--json`) and an MCP server give the same answers.

The anchor domain is software projects: issues, pull requests, commits and architecture decision records (ADRs).

## 2. Main parts

![architecture](diagrams/architecture.svg)

| Part | Job | Where |
|---|---|---|
| S0 mappers | Read structured records and emit candidates. No model. | `<domain>/mappers.py` |
| S1 extractor | An LLM behind a local, OpenAI-compatible endpoint. It reads prose through a JSON schema and emits candidates with a `modality` label. | `s1.py`, `llm.py` |
| Categorizer | A classifier model. It gives P(yes) that a quote supports a fact, and triage labels. | `categorizer.py` |
| Filter chain | Reject candidates cheaply, with one reason each. | `pipeline.py` |
| Alignment | Find the existing entity for a name: key, alias, then embedding. | `align.py` |
| Gate (S2) | Check classes, ranges, enums, and SHACL shapes on the delta. | `s2.py`, `schema.py` |
| Store | An embedded database file. Sources stay in a hash-named folder. Parquet is the export format. | `db.py`, `sources.py` |
| Surfaces | CLI, MCP server (read-only by default), SPARQL view, review commands. | `cli.py`, `mcp_server.py`, `review.py` |
| Roles | `models.yaml` binds roles (extractor, embedder, categorizer) to engines. | `roles.py`, `config.py` |

The code is about 3,100 lines of Python 3.12.

### Names in the diagrams

The diagrams use plain names. The text uses the technical terms. Both mean the same part.

| In the diagrams | In the text |
|---|---|
| Rule-based mappers | S0 mappers |
| LLM extractor | S1 extractor |
| Evidence scorer | Categorizer |
| Pre-checks | Filter chain |
| Entity matching | Alignment |
| Validation gate | S2 gate |
| Fact store | Store |
| Query tools | Surfaces (CLI, MCP, SPARQL) |
| Held fact | Quarantined candidate |
| Rules-only run | S0-only run |

### Pluggable roles

Each model-backed part is a **role**. `models.yaml` binds a role to an engine. A new engine needs no code change when it meets the role's contract.

| Role | Contract | Default in this repository |
|---|---|---|
| `s1_extractor` | OpenAI-compatible chat endpoint that follows a JSON schema | Nemotron-3.5-Bolt-E4B served by oMLX |
| `embedder` | OpenAI-compatible embeddings endpoint | embeddinggemma-2 (768 dimensions) |
| `categorizer` | Yes/no and choice answers with a probability for each option | Decision-2.0-Sol-2B, in process, on the Apple GPU |
| Store | One file with ACID writes and vector columns | DuckDB, with Parquet export |

The engine knows roles, not model names. Models run outside the engine except the categorizer. Another local server or a remote endpoint can serve a role; the key is sent only to loopback hosts unless a flag allows more.

## 3. The life of one candidate

![lifecycle](diagrams/lifecycle.svg)

The engine checks each candidate in this order:

1. **Schema.** The predicate and classes must exist. Keyed classes must have a key. Strict keys (`#12`, `ADR-7`, SHAs) must match their pattern.
2. **Modality.** The extractor labels each fact `factual`, `negated`, `hypothetical` or `counterfactual`. Only `factual` continues.
3. **Self loop.** A fact like `ADR-3 supersedes ADR-3` stops here.
4. **Quote.** The quote must exist in the chunk. Short quotes (under 8 characters) from S1 are refused.
5. **Gate.** Domain, range, enum and SHACL checks. A second value for a one-value predicate is a `conflict`.
6. **Support.** The categorizer must give P(yes) of 0.5 or more that the quote states the fact.

A candidate that fails any check becomes a proposal. A candidate that passes all of them becomes an assertion with an evidence row.
The order puts cheap checks first and the model call last.

Two examples show why the checks exist:

- ADR-12 says an Auth proxy "would have depended on the MCP server, but it will not be built." The extractor labels this `counterfactual`. The modality check refuses it.
- A small model wrote `ADR-8 supersedes ADR-7` with a quote from another line. The quote check and the support check refuse it.

## 4. Time, proof and idempotence

- Each assertion has `valid_from`, `recorded_at` and `retracted_at`. A query with `as_of` shows what the store believed at that time.
- `owler verify` rereads the stored source and compares every quote with its anchor. A changed source byte makes this check fail.
- Ingest is idempotent. The same source, extractor version and prompt give the same result. An interrupted ingest resumes.
- IDs are time-sortable (ULID style). Each row has a `namespace`. These rules keep a later move to many machines possible. Distribution itself is not built.

## 5. How people and agents use it

- **CLI.** Every command has `--json`. Exit codes: 0 ok, 1 error, 2 check failed, 3 missing dependency.
- **MCP.** 21 tools over stdio: search, entity, evidence (with optional source context), lineage (a whole replacement chain with quotes), SPARQL, competency questions, proposals, schema, stats, and `find_<class>` / `get_<class>` made from `schema.yaml`. The server is read-only. `--allow-review` adds three review tools.
- **Review.** `owler review list|show|accept|reject|reject-all`. A reviewer may override a judgement (low support, non-factual, low triage confidence). A reviewer may not override a hard rule (bad quote, bad domain, conflict). Accepting a schema proposal does not edit `schema.yaml`.

![review](diagrams/review.svg)

## 6. The golden dataset (`examples/software-gold50`)

### 6.1 Why it exists

The first example set was too small to trust: 8 S1 facts, 6 issues, 19 questions. The second set, **software-gold50**, is the default for the demo, `smoke`, the tests and the evaluation.
It describes a fictional software project. Its `schema.yaml` and `mappers.py` are byte copies of the first set. The engine code does not change.

### 6.2 What is in it

![gold anatomy](diagrams/gold-anatomy.svg)

| Item | Count | Note |
|---|---|---|
| Tracker records | 70 | 54 issues and 16 pull requests |
| Commits | 27 | including one commit that closes two issues |
| ADRs | 20 | statuses: accepted, superseded, proposed, rejected |
| **S0 gold facts** | **324** | authoredBy 97, state 70, label 58, title 47, fixes 32, status 20 |
| **S1 gold facts** | **63** | affects 31, dependsOn 27, supersedes 5. 39 explicit, 24 implicit |
| **Triage labels** | **54** | every issue: bug 25, feature 17, question 12 |
| **Negatives** | **29** | S1: 20 (negated 10, counterfactual 4, hypothetical 3, decoy 3). S0: 9 |
| **Competency questions** | **25** | include `FILTER NOT EXISTS` and property paths (`dependsOn+`) |

### 6.3 What makes the data hard on purpose

- **Terse and long issues.** A one-word issue ("crash"), an issue with an empty body, and one that rambles.
- **Spanish.** ADR-22 is fully Spanish. Several issues mix Spanish and English. One negative is Spanish ("Si la hubiéramos adoptado ...").
- **Near-miss closing keywords.** `Refs #31`, `Towards #43`, "Relacionado con #49, pero no lo cierra", and "This does not fix #31".
- **Case and accents.** `Dave` and `dave` are one person. `@josé-núñez` is a valid handle.
- **Supersession in three styles.** Explicit ("supersedes ADR-7"), passive ("ADR-18 is replaced by this decision") and implicit ("Instead of the nightly job from ADR-19, ...").
- **`dependsOn` in many words.** "depends on", "needs", "relies on", "requires", "waits for", "calls", "lives inside", and an ellipsis ("so does the Review queue").
- **Decoys.** "does not supersede", "would depend", "Had it been accepted, it would have superseded ADR-14", and "which was already left behind in ADR-3".

An **explicit** fact uses the predicate's own words. An **implicit** fact needs coreference ("It depends on ..."), a paraphrase, or a topic sentence ("We will use DuckDB for the Storage layer" gives `affects`).

### 6.4 How the gold is checked

![verification](diagrams/verification.svg)

`check_gold.py` runs the first three layers without any model server. A discard port is the model URL, so a stray model call fails at once.

1. **Static.** All YAML parses. Every class and predicate exists in `schema.yaml`. Every one of the 63 gold quotes and 29 negative quotes is verbatim inside exactly one chunk. `gold.yaml` and `s1_evidence.yaml` list the same facts in the same order.
2. **S0-only run.** The mappers run with S1 off. Result: S0 recall 1.0 (324 of 324). The script also lists which negatives the mappers emit. It is a known gap that the closing-keyword mapper once emitted "does not fix #31"; the mapper now has a negation check.
3. **Oracle run.** S1 is replaced by the gold facts, plus the non-factual negatives with their true modality. The categorizer is replaced by the gold triage. Result: precision and recall 1.0, 25 of 25 questions, triage 1.0, 17 negatives routed to proposals. This proves the gold passes the gate and every question can be answered. It does not measure any model.
4. **Live audit.** With `--home <store>`, the script lists negatives that were wrongly accepted and gold facts that are missing, by predicate.

A leak test feeds every negative in as `factual`. Precision drops to 0.787 and questions cq15 and cq21 to cq24 fail. So the questions detect leaked negatives, not only missing facts.

### 6.5 How the metrics use the gold

| Metric | Computed as | Floor (`gold.yaml`) |
|---|---|---|
| Provenance | Share of evidence rows whose quote re-verifies against the stored source | 1.0 |
| Required fields | Share of entities with all required predicates (SHACL) | 1.0 |
| S0 recall | Gold S0 facts found in the store | 1.0 |
| S1 precision | Accepted S1 facts that are in the gold. A negative that gets accepted lowers this. | 0.90 |
| S1 recall | Gold S1 facts found | 0.80 |
| Categorizer AUC | How well P(yes) separates gold S1 candidates from the rest | 0.85 |
| Triage | Accuracy on the issues the model answered, and coverage (share answered) | 0.90 and 0.60 |
| CQ coverage | Share of the 25 questions with exactly the expected rows | 0.80 |
| Quarantined | Number of pending quarantine rows. A cap, not a floor. | max 90 |

The floors sit a little below the measured values. They guard against regressions. They are not quality claims.

### 6.6 What the first live run measured

Nemotron-3.5-Bolt-E4B as extractor, Decision-2.0-Sol-2B on the GPU, embeddinggemma-2:

| Metric | Value |
|---|---|
| S1 precision / recall | 0.964 / 0.841 |
| Recall by predicate (first run) | supersedes 5/5, affects 26/31, dependsOn 22/27 |
| Negatives accepted (first run) | 0 of 20 |
| Categorizer AUC | 0.906 (58 positives, 7 negatives) |
| Triage | 0.944 on the 36 of 54 issues it answered |
| CQ coverage | 0.84 |
| Provenance | 1.0 |
| Run time | about 4 minutes 40 seconds live; about 2 seconds offline |

### 6.7 The replay cache

Live runs take minutes and need three model servers. `s1_cache.jsonl` stores every extractor answer and every categorizer answer, keyed by a hash of model, prompt, schema and input.
`owler demo --offline`, `owler smoke` and the tests read it. They repeat the live run exactly. A new model, a new prompt or a new schema needs a new recording (`demo --live`, then `cache export`).

### 6.8 Known limits of the gold

- One annotator and a closed world. There is no agreement score. Some labels are debatable: the triage of #57 and #14, `ADR-8 affects MCP server`, and `Review queue dependsOn Write lock`.
- Only ADRs are S1 sources. Hypothetical text in issue bodies is never extracted; it only tests triage.
- Triage has 12 `question` items. Per-class error bars are wide.
- Decoy negatives are not scored on their own. They only lower precision when accepted.
- The data is fictional and small. A good score here does not predict a score on a real repository.

## 7. Tests

The suite has end-to-end tests only, and it runs in about 8 seconds offline:

- The pipeline meets the floors in `gold.yaml`, and ten bad candidates are all refused.
- The CLI keeps its JSON and exit codes. A Parquet snapshot restores a store that verifies. A tampered source is detected.
- The MCP server works over stdio. Review tools exist only with `--allow-review`.
- The review loop: accept, refuse a hard rule, merge, bulk reject.
- Ingest robustness: re-ingest is idempotent, an interrupted ingest resumes.
- One live test (`OWLER_E2E_LIVE=1 uv run pytest -m live`) runs `doctor` and a full live demo. Use it at validation stages only.

## 8. How to run it

```
uv sync
uv run owler doctor              # checks schema, DuckDB, key, model server, embeddings, chat, categorizer
uv run owler demo --offline      # about 2 s, no servers
uv run owler demo                # live embeddings; model answers from the replay cache
uv run pytest                    # offline end-to-end tests
uv run owler --home .owler/demo entity ADR-10
uv run owler --home .owler/demo review list
uv run python examples/software-gold50/check_gold.py     # gold checks, no model
```

To use the MCP server in Claude Code, read `docs/mcp-testing.md`.

## 9. Open items

- Real data. All results come from fictional fixtures.
- Recall: `affects` and `dependsOn` still miss about one fact in six.
- Search is brute force. DuckDB `vss` and `fts` are the next step for large stores.
- Mapper code runs without a sandbox.
- Memory use is not measured in a reliable way.

The full list is in `docs/open-questions.md`. Every decision is in `docs/decisions.md`.
