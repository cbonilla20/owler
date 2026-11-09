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
| **Core schema** | Classes and predicates that are true in any domain. Owler ships them. A domain extends them. |
| **Domain pack** | The classes and predicates that one domain adds to the core. |
| **Discovery** | A run where the extractor may say that nothing in the schema fits. Its answers go to review only. |
| **Schema gap** | A refused discovery candidate: a relation or a kind of thing that the schema cannot hold yet. |
| **Block facts** | Facts that a parser reads from Mermaid flowcharts and folder trees (S0). |
| **Correction** | A reviewer's fix to a refused candidate. Every check runs again. The origin is `review`. |

## 1. Purpose

Owler is an **ontology engine and harness**. It pairs a coding agent with a deterministic engine. Together they turn raw project artifacts into an evidence-grounded knowledge graph, without semantic drift.

The work is shared. The agent drafts the schema and the mappers. The engine ingests the data, validates each fact and stores it. Developers and AI agents then query the graph through a CLI or an MCP server. Every answer is anchored to a verifiable, verbatim quote from the source.

Owler has four layers:

| Layer | What it is |
|---|---|
| **Harness** | CLI (`--json`), MCP server, review loop, `doctor`, `models.yaml`, tests |
| **Engine** | S0 mappers, S1 extraction, filter chain, alignment, gate, DuckDB store |
| **Domain** | A folder with `schema.yaml` and `mappers.py`. The engine has no domain knowledge |
| **Test assets** | The golden dataset that measures the other layers (section 7) |

Three rules shape the design:

1. **A model proposes. A deterministic gate decides.** The LLM never writes to the store directly.
2. **Unknowns do not change the schema.** Anything the schema cannot hold goes to a proposal queue.
3. **Humans and agents use one surface.** The CLI (`--json`) and an MCP server give the same answers.

The anchor domain is software projects: issues, pull requests, commits and architecture decision records (ADRs).

## 2. Main parts

Ingest first stores each source by its SHA-256 hash and splits it into chunks. The S0 mappers read structured records. S0 parsers read the Mermaid flowcharts and folder trees in documents. The S1 extractor reads the prose of documents only. It sees only the predicates that its source lists. Both emit candidates. Every candidate takes the same write path to the fact store. Refused candidates go to the proposals queue. When a reviewer accepts a proposal, the engine runs every check again.

![architecture](diagrams/architecture.svg)

| Part | Job | Where |
|---|---|---|
| Source store | Keep raw bytes by SHA-256 and split them into chunks with locators. `owler verify` reads it again. | `sources.py` |
| S0 mappers | Read structured records and emit candidates. No model. | `<domain>/mappers.py` |
| Block parsers | With `blocks: true`: a Mermaid arrow becomes `dependsOn`; a subgraph, a list box or a folder level becomes `partOf`. The labels are the names. The extractor does not see these blocks. | `blocks.py` |
| S1 extractor | Call the `s1_extractor` role through a JSON schema. Label each fact with a `modality`. Run only on source kinds with `s1` set. A list there limits the prompt to those predicates and to the classes that they use. `--discover` uses the `s1_discoverer` role. Cache each answer for replay. | `s1.py`, `llm.py` |
| Engine | Run ingest for each chunk. Run the commit path for each candidate. | `engine.py` |
| Pre-checks | Schema check, then the filter chain (modality, self loop, quote). Each refusal has one reason. | `engine.py`, `pipeline.py` |
| Entity matching | Find the existing entity for a name: key, alias, then embedding. A near match becomes a merge proposal. | `align.py`, `embed.py` |
| Gate (S2) | Check classes, ranges, enums, and SHACL shapes on the delta. | `s2.py`, `schema.py` |
| Categorizer | Give P(yes) that a quote states an S1 fact. Give triage labels for S0 records. | `categorizer.py` |
| Fact store | One DuckDB file: entities, assertions, evidence, proposals, runs and the LLM cache. Parquet is the export format. | `db.py` |
| Schema | A domain's `schema.yaml` extends Owler's core (`Component`, `Concept`, `partOf`, `dependsOn`, `informs`). The domain's own definitions win. | `schema.py`, `schemas/core.yaml` |
| Review | List, accept, correct or reject proposals. Rename entities. Accept and correct run the commit path again. | `review.py`, `review_cli.py` |
| Report | After ingest: accepted facts with quotes, refusals by reason, hints, and possible schema additions from discovery. | `report.py` |
| Surfaces | CLI, MCP server (read-only by default), SPARQL over an RDF view built on demand (with PROV-O and Dublin Core terms), competency questions, a full-graph SHACL check. | `cli.py`, `mcp_server.py`, `query.py` |
| Roles | `models.yaml` binds roles (extractor, embedder, categorizer) to engines. | `roles.py`, `config.py` |

The categorizer scores all S1 facts of a chunk in one call, before the checks. The support check compares this score with the floor at the end.

The code is about 4,200 lines of Python 3.12.

### Names in the diagrams

The diagrams use plain names. The text uses the technical terms. Both mean the same part.

| In the diagrams | In the text |
|---|---|
| Rule-based mappers | S0 mappers |
| LLM extractor | S1 extractor |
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

| Role | Contract | Default in this repository |
|---|---|---|
| `s1_extractor` | OpenAI-compatible chat endpoint that follows a JSON schema | Nemotron-3.5-Bolt-E4B served by oMLX |
| `s1_discoverer` | The same contract. Only `ingest --discover` uses it, and its output goes to review only | Qwen3.6-35B served by oMLX. Without it, `s1_extractor` is used |
| `embedder` | OpenAI-compatible embeddings endpoint | embeddinggemma-2 (768 dimensions) |
| `categorizer` | Yes/no and choice answers with a probability for each option | Decision-2.0-Sol-2B, in process, on the Apple GPU |
| Store | One file with ACID writes and vector columns | DuckDB, with Parquet export |

The engine knows roles, not model names. Models run outside the engine except the categorizer. Another local server or a remote endpoint can serve a role; the key is sent only to loopback hosts unless a flag allows more.

## 3. The life of one candidate

A candidate is one fact that S0 rules or the S1 model propose after they read a chunk. An example is `ADR-7 supersedes ADR-3` with the quote "This decision supersedes ADR-3." The candidate is not true yet. This section follows one candidate from the chunk to the store or to the review queue.

![lifecycle](diagrams/lifecycle.svg)

Read the diagram from left to right. Each check asks one question. If the answer is no, the candidate goes to the proposals queue with a reason. The engine checks each candidate in this order:

1. **Schema.** The predicate and classes must exist. Keyed classes must have a key. Strict keys (`#12`, `ADR-7`, SHAs) must match their pattern.
2. **Modality.** The extractor labels each fact `factual`, `negated`, `hypothetical` or `counterfactual`. Only `factual` continues.
3. **Self loop.** A fact like `ADR-3 supersedes ADR-3` stops here.
4. **Quote.** The quote must exist in the chunk. Short quotes (under 8 characters) from S1 are refused.

Then the engine matches the subject and the object to known entities by key, alias or vector. This step does not refuse a candidate.

5. **Gate.** Domain, range, enum and SHACL checks. A second value for a one-value predicate is a `conflict`.
6. **Support.** This check applies only to S1 facts. The categorizer must give P(yes) of 0.5 or more that the quote states the fact.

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
| `s1_discoverer` | A larger model, for discovery only. | It found nine times more candidates and invented no identifiers (48). |
| `blocks: true` | Parsers read Mermaid flowcharts and folder trees. The extractor does not see them. | Models read diagram code badly: they use node IDs as names and read list boxes as dependencies (49). |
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

## 6. How people and agents use it

- **CLI.** Every command has `--json`. Exit codes: 0 ok, 1 error, 2 check failed, 3 missing dependency.
- **MCP.** 25 tools over stdio for the golden domain (11 generic tools, and a find and a get tool for each class): search, entity, evidence (with optional source context), lineage (a whole replacement chain with quotes), SPARQL, competency questions, proposals, schema, stats, and `find_<class>` / `get_<class>` made from `schema.yaml`. The server is read-only. `--allow-review` adds three review tools.
- **Report and checks.** `owler report` (also `ingest --report` and the MCP tool `owler_report`). `owler check-graph` runs SHACL on the whole store. `owler verify` reads every quote again.
- **From any folder.** The store and the domain come from the project that you are in. The model key and `models.yaml` come from `~/.config/owler/`. Owler reads only `OWLER_*` keys from a `.env` file.
- **Review.** `owler review list|show|accept|correct|relabel|reject|reject-all`. A reviewer may override a judgement (low support, non-factual, low triage confidence). A reviewer may not override a hard rule (bad quote, bad domain, conflict). A reviewer may correct a refused candidate (class, predicate, name or quote): the corrected fact passes every check again and is stored with origin `review`. A reviewer may rename an entity; the old name stays as an alias. Accepting a schema proposal does not edit `schema.yaml`.

![review](diagrams/review.svg)

## 7. The golden dataset (`examples/software-gold50`)

### 7.1 Why it exists

The first example set was too small to trust: 8 S1 facts, 6 issues, 19 questions. The second set, **software-gold50**, is the default for the demo, `smoke`, the tests and the evaluation.
It describes a fictional software project. Its `schema.yaml` and `mappers.py` are byte copies of the first set. The engine code does not change.

### 7.2 What is in it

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
2. **S0-only run.** The mappers run with S1 off. Result: S0 recall 1.0 (324 of 324). The script also lists which negatives the mappers emit. It is a known gap that the closing-keyword mapper once emitted "does not fix #31"; the mapper now has a negation check.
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
| Categorizer AUC | How well P(yes) separates gold S1 candidates from the rest | 0.85 |
| Triage | Accuracy on the issues the model answered, and coverage (share answered) | 0.90 and 0.60 |
| CQ coverage | Share of the 25 questions with exactly the expected rows | 0.80 |
| Quarantined | Number of pending quarantine rows. A cap, not a floor. | max 90 |

The floors sit a little below the measured values. They guard against regressions. They are not quality claims.

### 7.6 What the first live run measured

Nemotron-3.5-Bolt-E4B as extractor, Decision-2.0-Sol-2B on the GPU, embeddinggemma-2:

| Metric | Value |
|---|---|
| S1 precision / recall | 0.948 / 0.873 |
| Recall by predicate | supersedes 5/5, affects 27/31, dependsOn 23/27 (ADR prompt scoped to its 3 predicates, decision 46) |
| Negatives accepted | 0 of 20 |
| Categorizer AUC | 0.892 (61 positives, 14 negatives) |
| Triage | 0.944 on the 36 of 54 issues it answered |
| CQ coverage | 0.84 |
| Provenance | 1.0 |
| Run time | about 4 minutes 40 seconds live; about 2 seconds offline |

### 7.7 The replay cache

Live runs take minutes and need three model servers. `s1_cache.jsonl` stores every extractor answer and every categorizer answer, keyed by a hash of model, prompt, schema and input.
`owler demo --offline`, `owler smoke` and the tests read it. They repeat the live run exactly. A new model, a new prompt or a new schema needs a new recording (`demo --live`, then `cache export`).

### 7.8 Known limits of the gold

- One annotator and a closed world. There is no agreement score. Some labels are debatable: the triage of #57 and #14, `ADR-8 affects MCP server`, and `Review queue dependsOn Write lock`.
- Only ADRs are S1 sources. Hypothetical text in issue bodies is never extracted; it only tests triage.
- Triage has 12 `question` items. Per-class error bars are wide.
- Decoy negatives are not scored on their own. They only lower precision when accepted.
- The data is fictional and small. A good score here does not predict a score on a real repository.

## 8. Tests

The suite has end-to-end tests only, and it runs in about 15 seconds offline:

- The pipeline meets the floors in `gold.yaml`, and ten bad candidates are all refused.
- The CLI keeps its JSON and exit codes. A Parquet snapshot restores a store that verifies. A tampered source is detected.
- The MCP server works over stdio. Review tools exist only with `--allow-review`.
- The review loop: accept, refuse a hard rule, merge, bulk reject.
- Ingest robustness: re-ingest is idempotent, an interrupted ingest resumes.
- Correct and relabel run every check again. The report counts every candidate. The full-graph check finds 20 planted violations.
- The core schema and the scope for each source. Discovery turns misfits into suggestions. Diagrams and trees are parsed and hidden from the extractor. Markdown-tolerant quotes stay exact. The CLI works from any folder.
- One live test (`OWLER_E2E_LIVE=1 uv run pytest -m live`) runs `doctor` and a full live demo. Use it at validation stages only.

## 9. How to run it

```
uv sync
uv run owler doctor              # checks schema, DuckDB, key, model server, embeddings, chat, categorizer
uv run owler demo --offline      # about 2 s, no servers
uv run owler demo                # live embeddings; model answers from the replay cache
uv run pytest                    # offline end-to-end tests
uv run owler --home .owler/demo entity ADR-10
uv run owler --home .owler/demo review list
uv run python examples/software-gold50/check_gold.py     # gold checks, no model

# new material, in a scratch store
owler init --domain ~/domains/mine          # schema.yaml with extends: [core]
owler ingest docs --kind doc --discover --report discover.md
owler ingest docs --kind doc --report report.md
owler review correct <id> --predicate partOf --note "containment"
owler check-graph
```

To use the MCP server in Claude Code, read `docs/mcp-testing.md`.

## 10. Open items

- Yield on real prose is about one candidate for each ten chunks. The model for steady-state extraction is being measured.
- The support check reads names in one list as support. Prose lists need golden negatives.
- One diagram arrow can mean a dependency, a data flow or a sequence. The parser reads all arrows as `dependsOn`.
- Recall on the golden set: `affects` and `dependsOn` still miss about one fact in seven.
- Search is brute force. DuckDB `vss` and `fts` are the next step for large stores.
- Mapper code runs without a sandbox.
- Memory use is not measured in a reliable way.

The full list is in `docs/open-questions.md`. Every decision is in `docs/decisions.md`.

## 11. Ideas the design rests on

Each row is a technique the code uses, the decision that chose it, and the file that holds it.

| Idea | What it means in Owler | Decision | Where |
|---|---|---|---|
| **A model proposes, a rule decides** | Models only emit candidates. A deterministic gate is the only writer. A wrong model answer becomes a proposal, not a fact. | rule 1, 6 | engine.py `commit` |
| **Rules before models** | Structured records go through plain Python mappers (S0). The LLM (S1) reads only prose documents. | D2, 7, 33 | `mappers.py`, `s1.py` |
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
| **Record and replay** | Model answers are cached by a hash of model, prompt, schema and input. Tests replay them offline and stay deterministic. | 13, 25 | `llm_cache`, `s1_cache.jsonl` |
| **Gold with negatives** | The gold set lists facts that must exist and look-alikes that must not. An oracle run proves the gold itself passes the gate. | gold | `examples/software-gold50` |

## 12. References

Each item below is tied to a decision. All were checked on 2026-11-08: the page or abstract exists and says what the row claims. "Checked" does not mean that the full paper was read. The full list, with notes, is in `docs/references.md`.

**Standards**

| Item | Decision | Use in Owler |
|---|---|---|
| W3C SHACL Recommendation | 6, 8 | **Used.** `pyshacl` checks each candidate and its 1-hop neighbours. |
| RDF / RDFS (`rdflib`) | 5, D3 | **Used.** Graph projection for SPARQL. Subclass triples go into every delta. |
| W3C PROV-O, schema.org, Dublin Core | D6, 38 | **Used in the SPARQL view.** `same_as` in `schema.yaml` adds `dcterms:`, `prov:` and `schema:` terms. Each fact is a `prov:Entity` derived from its evidence, which is quoted from its source. The store keeps its own terms. |
| W3C R2RML / Direct Mapping | 7 | **Not used, by decision.** S0 mappers are plain Python functions. |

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

