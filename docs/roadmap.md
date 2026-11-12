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
- **The weak spot:** precision on real prose is 0.53 with Nemotron. Qwen3.6-35B reaches 0.75; it did not fit in
  36 GB next to the float32 categorizer (about 21 GB + 13 GB). The 4-bit MLX categorizer (6.5 GB, decision 51) should
  make room; not yet run together.

## Next steps

Status: `todo`, `doing`, `done` (with the decision number), `parked`.

| # | Step | Why | Done when | Status |
|---|---|---|---|---|
| 1 | Categorizer in half precision -> **4-bit MLX conversion** (`moritalous/Decision-2.0-Sol-2B-MLX-4bit`, user's choice) | Unblocks Qwen as the S1 extractor | Memory 13.3 -> 6.5 GB peak, AUC 0.892 -> 0.888, identical across runs; S1 recall 0.873 -> 0.810 and triage coverage 0.667 -> 0.611 (all floors pass) | done (decision 51) |
| 2 | Frozen labelled real-data set (40-100 facts from the first trial's design docs, diagrams parsed) | Extractor changes are judged on new samples today (+-15 points of noise) | Set stored untracked under `.owler/realdata/`, a script scores precision on it | todo |
| 3 | Switch S1 to Qwen3.6-35B if it fits | 0.53 -> 0.75 precision on real prose | Qwen + MLX categorizer server run together under `measure_memory.py` (count the categorizer server's process too); golden set re-recorded with Qwen and every floor in `gold.yaml` passes | golden half done (decision 53: runs phased, precision 0.981, recall 0.810, CQ 20/25); real-data half needs 2 |
| 4 | Real-prose error fixes: sections/tables taken as components, reversed direction, `informs` on non-concepts | Most common errors in the labelled samples | Measured on the set from step 2; include thinking on (decision 54: 4 vs 14 wrong candidates on the golden set) | todo (needs 2) |
| 5 | Co-listed names: negatives in `negatives.yaml` + filter that refuses a relation whose quote only enumerates both names | "tools: a, b, c" became pairwise `dependsOn` with P(yes) 0.5-0.9 | AUC measures the case; the filter refuses it | todo |
| 6 | Arrow meaning in diagrams: per-source mapping of arrow styles or labels to predicates (or a generic `linksTo`) | `blocks: true` reads every arrow as `dependsOn` | Measured on diagrams with known meaning | todo |
| 7 | Merge threshold per class in `schema.yaml` (no embedding merges for file-like or code-like names) | 50/50 merge proposals on the first trial were wrong | Measured on the gold set's merge decisions | todo |
| 8 | Changelog: `Release`/`Change` class keyed by version, `changes` predicate, S0 mapper for Keep a Changelog headings | 29 refused candidates invented issue/ADR numbers for changelog lines | Changelog of a real project ingests with no invented keys | todo |
| 9 | Schedule `owler check-graph` after merges, reviews and schema edits (launchd or CI) | Full SHACL pass exists (decision 39) but nothing runs it | Runs unattended and reports violations | todo |
| 10 | `rejectsAlternative` in a separate S1 pass | Main-prompt version cost 3 facts and 2 CQs (decision 40) | Re-measured with the patch in `examples/software-gold50/experiments/` | todo |
| 11 | Fix failing CQs cq18, cq20, cq24, cq25 | Missing `dependsOn`/`affects` facts | 25/25 or each failure explained | todo |
| 12 | Categorizer thresholds for the 4-bit model (`support_min`, `triage_min`) | 4-bit scores true facts 0.05-0.1 lower: 4 gold `affects` facts and 3 triage labels fell just under the thresholds | Thresholds chosen on the set from step 2, golden floors re-checked, recall lost in decision 51 recovered without accepting negatives | todo (needs 2) |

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
| S7 | **Incremental refresh** | Re-ingest after new commits/ADRs | Idempotent ingest, entity resolution, `check-graph` | partial (not scheduled, merge threshold) |
| S8 | **Contradictions and stale docs** | A doc says X, a newer ADR says not X | SHACL/SPARQL rules across documents | not yet |
| S9 | **Rejected alternatives** | "Did we consider Postgres? Why not?" | `rejectsAlternative` | not yet (step 10) |
| S10 | **Non-software domain** | Research notes, meeting minutes, legal text | The engine is really domain-agnostic | not yet |
| S11 | **Portable snapshots** | Export Parquet, restore elsewhere, query with another engine | Scale-out path | covered (66/66 re-verify) |

Focus first on S1, S3 and S5: they are the reason Owler exists and where its current gaps show.

## Follow-up rules

- Judge extractor and prompt changes only on the frozen set from step 2 and on the golden set, never on new samples.
- Real-data runs stay under `.owler/realdata/`, never in `examples/` or commits.
- Update the status columns here when a step moves; add the decision number when it closes.
