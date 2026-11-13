# Owler: roadmap and usage scenarios

What to build next, in order, and the scenarios Owler must serve. Written 2026-11-12. Unresolved details live in
`open-questions.md`; when an item here is done, record it in `decisions.md` and tick it below.

## Where we are

- MVP engine done and measured on `examples/software-gold50`: provenance 1.00, S0 recall 1.00, S1 precision/recall
  0.948 / 0.873, 21/25 competency questions.
- All findings in `reviews/2026-11-08-code-review.md` are fixed.
- Machine setup is configuration (decision 52): servers, models and paths live in a models profile (`profiles/`);
  the categorizer is an HTTP endpoint by default; torch/mlx are optional extras.
- One real-data trial (on a private project, not in the repository). It produced most of the open items.
- **The weak spot:** precision on real prose is 0.53 with Nemotron. Qwen3.6-35B reaches 0.75 but is parked (memory, step 3).
- **Anchor for feature work (user direction, 2026-11-12, confirmed 2026-11-13 by decision 61):** Nemotron
  **without thinking** is the default extractor and the baseline every new feature is measured against (golden set
  with the 4-bit MLX categorizer: S1 precision 0.944, recall 0.810, CQs 21/25). Qwen serves `ingest --discover`.
  Spark, thinking (decision 54) and Qwen as extractor stay optional engines; choosing the extractor waits for a
  bigger labelled real-data set (step 2): on 4 docs, run-to-run noise was as large as the gaps between models.

## Next steps

Status: `todo`, `doing`, `done` (with the decision number), `parked`.

| # | Step | Why | Done when | Status |
|---|---|---|---|---|
| 1 | Categorizer in half precision -> **4-bit MLX conversion** (`moritalous/Decision-2.0-Sol-2B-MLX-4bit`, user's choice) | Unblocks Qwen as the S1 extractor | Memory 13.3 -> 6.5 GB peak, AUC 0.892 -> 0.888, identical across runs; S1 recall 0.873 -> 0.810 and triage coverage 0.667 -> 0.611 (all floors pass) | done (decision 51) |
| 2 | Frozen labelled real-data set (40-100 facts from the first trial's design docs, diagrams parsed) | Extractor changes are judged on new samples today (+-15 points of noise) | Set stored untracked under `.owler/realdata/`, a script scores precision on it | doing: labelling kit outside the repository (pooled, blind; waiting for labels) |
| 3 | Qwen3.6-35B as S1 extractor: **parked, known better** | Golden set precision 0.981 vs 0.944, real prose 0.75 vs 0.53; but it brings memory handling (phasing, unloading: decision 53), which is ops, not the ontology | Revisit when memory is not the constraint; meanwhile look for the same gains with Nemotron-sized models (thinking, prompts, filters, thresholds) | parked |
| 4 | Real-prose error fixes: sections/tables taken as components, reversed direction, `informs` on non-concepts | Most common errors in the labelled samples | Measured on the set from step 2; include thinking on (decision 54: 4 vs 14 wrong candidates on the golden set) | todo (needs 2) |
| 5 | Co-listed names: negatives in `negatives.yaml` + filter that refuses a relation whose quote only enumerates both names | "tools: a, b, c" became pairwise `dependsOn` with P(yes) 0.5-0.9 | AUC measures the case; the filter refuses it | done (decision 58): `CoListedFilter` in the S1 pipeline |
| 6 | Arrow meaning in diagrams: per-source mapping of arrow styles or labels to predicates (or a generic `linksTo`) | `blocks: true` reads every arrow as `dependsOn` | Measured on diagrams with known meaning | done (decision 57): per-source arrow rules (label, style, default, reverse) + neutral core `linksTo` |
| 7 | Merge threshold per class in `schema.yaml` (no embedding merges for file-like or code-like names) | 50/50 merge proposals on the first trial were wrong | Measured on the gold set's merge decisions | done (decision 55): name-shape guards + per-class `merge` policy; golden 6 -> 1 proposals, quality unchanged |
| 8 | Changelog: `Release`/`Change` class keyed by version, `changes` predicate, S0 mapper for Keep a Changelog headings | 29 refused candidates invented issue/ADR numbers for changelog lines | Changelog of a real project ingests with no invented keys | done (decision 56): parser + shipped `changelog` schema, no model call |
| 9 | Schedule `owler check-graph` after merges, reviews and schema edits (launchd or CI) | Full SHACL pass exists (decision 39) but nothing runs it | Runs unattended and reports violations | done (decision 59): fingerprint + saved result + `--if-needed`; schedule line in README |
| 10 | `rejectsAlternative` in a separate S1 pass | Main-prompt version cost 3 facts and 2 CQs (decision 40) | Re-measured with the patch in `examples/software-gold50/experiments/` | todo |
| 11 | Fix failing CQs cq18, cq20, cq24, cq25 | Missing `dependsOn`/`affects` facts | 25/25 or each failure explained | todo |
| 12 | Categorizer thresholds for the 4-bit model (`support_min`, `triage_min`) | 4-bit scores true facts 0.05-0.1 lower: 4 gold `affects` facts and 3 triage labels fell just under the thresholds | Thresholds chosen on the set from step 2, golden floors re-checked, recall lost in decision 51 recovered without accepting negatives | todo (needs 2) |
| 13 | **Visual dashboard to check a built ontology** (user request, 2026-11-13): a local, read-only page over a store: schema (classes, predicates, sources), entity graph with each fact's quote and source, refused candidates and merge proposals by reason, `check-graph` and `contradictions` results, competency questions pass/fail | Checking an ontology today means reading JSON from the CLI or MCP; a reviewer needs to see the graph, its evidence and its gaps at a glance | Opens on the stores of `examples/software-gold50` and the second real-data trial; every node and edge links to its verified quote; nothing writes to the store | done (decision 62): `owler dashboard`, built on the golden set and both real-data stores |

### Parked until a trigger

| Item | Trigger |
|---|---|
| DuckDB `vss` (HNSW) and `fts` (BM25) search | A store passes about 50k chunks |
| Media ingestion (PDF, images, audio) via MarkItDown / Qwen3-VL | Text path works on real data (steps 1-4) |
| Mapper sandboxing | Mappers come from anyone but the user |
| Real `review.allow()` policy | More than one reviewer |
| Parquet on object storage, many writers | More than one user of the same data |
| Typicality estimator for S1 | Real data shows off-topic items passing the support check |
| In-process MLX engine | oMLX becomes a problem |

## Usage scenarios

Each scenario exercises a different part of the system. "Covered" means it works today on the golden set;
"partial" means it works with known gaps; "not yet" means nothing supports it.

| # | Scenario | Example question | What it tests | State |
|---|---|---|---|---|
| S1 | **Decision lineage** (core case) | "Why did we choose DuckDB and what did it replace?" | `supersedes`, `owler_lineage`, verified rationale | covered |
| S2 | **Onboarding** a developer or agent to an unknown repo | "What are the main components and how do they depend on each other?" | `partOf`/`dependsOn` from design docs and diagrams | partial (precision on real prose) |
| S3 | **Impact analysis** before a change | "What depends on X? Which issues affect it?" | `dependsOn`, `affects` recall | partial (cq18/20/24/25 fail) |
| S4 | **Issue triage** | Classify a new issue and link it to components | Categorizer triage | partial (coverage 0.667) |
| S5 | **Coding-agent grounding over MCP** | Claude Code asks Owler before editing and cites the quote | MCP tools, `evidence` re-verification, usefulness of answers | covered (`mcp-testing.md`) |
| S6 | **Schema discovery for a new domain** | `ingest --discover` -> schema gaps -> `schema.yaml` | Cold-start loop, agent drafts the schema | covered once (first real-data trial) |
| S7 | **Incremental refresh** | Re-ingest after new commits/ADRs | Idempotent ingest, entity resolution, `check-graph` | partial: merge guards (55) and `check-graph --if-needed` (59) done; superseded facts of a re-ingested file (e.g. a changelog's `Unreleased`) stay until reviewed |
| S8 | **Contradictions and stale docs** | A doc says X, a newer ADR says not X | `owler contradictions` / MCP `owler_contradictions` | covered (decision 60): denials, facts only a replaced document states, one-value conflicts; golden set: 5 stale facts found |
| S9 | **Rejected alternatives** | "Did we consider Postgres? Why not?" | `rejectsAlternative` | not yet (step 10) |
| S10 | **Non-software domain** | Research notes, meeting minutes, legal text | The engine is really domain-agnostic | not yet |
| S11 | **Portable snapshots** | Export Parquet, restore elsewhere, query with another engine | Scale-out path | covered (66/66 re-verify) |

Focus first on S1, S3 and S5: they are the reason Owler exists and where its current gaps show.

## Follow-up rules

- Judge extractor and prompt changes only on the frozen set from step 2 and on the golden set, never on new samples.
- Real-data runs stay under `.owler/realdata/`, never in `examples/` or commits.
- Update the status columns here when a step moves; add the decision number when it closes.
