# Owler: roadmap and usage scenarios

What to build next, in order, and the scenarios Owler must serve. Written 2026-11-12. Unresolved details live in
`open-questions.md`; when an item here is done, record it in `decisions.md` and tick it below.

## Where we are

- MVP engine done and measured on `examples/software-gold50`: provenance 1.00, S0 recall 1.00, S1 precision/recall
  0.949 / 0.889, 22/25 competency questions (4-bit categorizer, decision 73).
- All findings in `reviews/2026-11-08-code-review.md` are fixed. `reviews/2026-11-13-architecture-review.md` (design,
  versioning, changelog, test footprint) is open: steps 14-19.
- Machine setup is configuration (decision 52): servers, models and paths live in a models profile (`profiles/`);
  the categorizer is an HTTP endpoint by default; torch/mlx are optional extras.
- Two real-data trials (untracked under `.owler/realdata/`). The first produced most of the open items. The second
  was a blind test: an agent drafted the schema from discovery only, and the result was scored against a modelling
  guide the team had written and the pipeline never saw (an answer key fixed before the run). Blind: precision 0.46
  on 100 labelled facts; 3 of the 6 expected kinds of thing and 0.55 of the expected relations had a match; 0.62 of
  the expected examples were found with the right kind. A diagnostic re-run (not blind) added the three missing kinds:
  6/6 kinds, 0.95 of relations, 0.77 of examples, precision 0.53. Of 42 findable examples and rules: 24 found both
  times, 7 were schema gaps (found once the class existed), 9 were extraction misses (class present, never
  extracted), 1 wrong kind, 1 regression. Lessons: discovery cannot propose a kind the text never names (processes,
  roles, rules); a free-text definition predicate is the biggest precision risk (decisions 64, 71).
- **The weak spot:** precision on real prose is 0.53 with Nemotron. Qwen3.6-35B reaches 0.75 but is parked (memory, step 3).
- **Since 2026-11-14 (decision 75) the default extractor is the Haiku agent** (golden: precision 1.00, recall 0.825, CQs 20/25). Before that, **anchor for feature work (user direction, 2026-11-12, confirmed 2026-11-13 by decision 61):** Nemotron
  **without thinking** is the default extractor and the baseline every new feature is measured against (golden set
  with the 4-bit MLX categorizer: S1 precision 0.949, recall 0.889, CQs 22/25 since decision 73). Qwen serves `ingest --discover`.
  Spark, thinking (decision 54) and Qwen as extractor stay optional engines; choosing the extractor waits for a
  bigger labelled real-data set (step 2): on 4 docs, run-to-run noise was as large as the gaps between models.

## Next steps

Status: `todo`, `doing`, `done` (with the decision number), `parked`.

| # | Step | Why | Done when | Status |
|---|---|---|---|---|
| 1 | Categorizer in half precision -> **4-bit MLX conversion** (`moritalous/Decision-2.0-Sol-2B-MLX-4bit`, user's choice) | Unblocks Qwen as the S1 extractor | Memory 13.3 -> 6.5 GB peak, AUC 0.892 -> 0.888, identical across runs; S1 recall 0.873 -> 0.810 and triage coverage 0.667 -> 0.611 (all floors pass) | done (decision 51) |
| 2 | Frozen labelled real-data set (40-100 facts from the first trial's design docs, diagrams parsed) | Extractor changes are judged on new samples today (+-15 points of noise) | Set stored untracked under `.owler/realdata/`, a script scores precision on it | done (decision 72): `.owler/realdata/score_frozen.py` scores any store against both trials' labels (396 + 194 facts) |
| 3 | Qwen3.6-35B as S1 extractor: **parked, known better** | Golden set precision 0.981 vs 0.944, real prose 0.75 vs 0.53; but it brings memory handling (phasing, unloading: decision 53), which is ops, not the ontology | Revisit when memory is not the constraint; meanwhile look for the same gains with Nemotron-sized models (thinking, prompts, filters, thresholds) | parked |
| 4 | Real-prose error fixes: sections/tables taken as components, reversed direction, `informs` on non-concepts | Most common errors in the labelled samples | Measured on the set from step 2; include thinking on (decision 54: 4 vs 14 wrong candidates on the golden set) | doing: decision 64 (drawn box diagrams no longer parsed as folder trees), decision 71 (definition shape). Left, from the second trial's labels: a box listing the data a component reads or serves taken as `partOf`, pipeline arrows read backwards, a denial ("non-staff users see nothing") stored as access |
| 5 | Co-listed names: negatives in `negatives.yaml` + filter that refuses a relation whose quote only enumerates both names | "tools: a, b, c" became pairwise `dependsOn` with P(yes) 0.5-0.9 | AUC measures the case; the filter refuses it | done (decision 58): `CoListedFilter` in the S1 pipeline |
| 6 | Arrow meaning in diagrams: per-source mapping of arrow styles or labels to predicates (or a generic `linksTo`) | `blocks: true` reads every arrow as `dependsOn` | Measured on diagrams with known meaning | done (decision 57): per-source arrow rules (label, style, default, reverse) + neutral core `linksTo` |
| 7 | Merge threshold per class in `schema.yaml` (no embedding merges for file-like or code-like names) | 50/50 merge proposals on the first trial were wrong | Measured on the gold set's merge decisions | done (decision 55): name-shape guards + per-class `merge` policy; golden 6 -> 1 proposals, quality unchanged |
| 8 | Changelog: `Release`/`Change` class keyed by version, `changes` predicate, S0 mapper for Keep a Changelog headings | 29 refused candidates invented issue/ADR numbers for changelog lines | Changelog of a real project ingests with no invented keys | done (decision 56): parser + shipped `changelog` schema, no model call |
| 9 | Schedule `owler check-graph` after merges, reviews and schema edits (launchd or CI) | Full SHACL pass exists (decision 39) but nothing runs it | Runs unattended and reports violations | done (decision 59): fingerprint + saved result + `--if-needed`; schedule line in README |
| 10 | `rejectsAlternative` in a separate S1 pass | Main-prompt version cost 3 facts and 2 CQs (decision 40) | Re-measured with the patch in `examples/software-gold50/experiments/` | todo |
| 11 | Fix failing CQs cq18, cq20, cq24, cq25 | Missing `dependsOn`/`affects` facts | 25/25 or each failure explained | doing: each failure explained (2026-11-14, `owler cq` now lists `missing`/`extra`). **cq18** passes since decision 73 (its `affects` facts scored 0.37 and 0.47: the categorizer reads the whole chunk, so it was a threshold problem, not the quote anchor); **cq20** Ingestion service `dependsOn` Embedding service / Mapper registry stated as "waits for" and "calls": never extracted; **cq24** Smoke test `dependsOn` Response cache stated as "relies on": never extracted; **cq25** #54 refused as `low_triage_confidence` (0.51) and #35, #55 accepted as questions wrongly: not a threshold problem: #35 and #55 are labelled wrongly with confidence 0.87 and 0.80 (decision 73). Next (needs the models and a re-recorded golden cache): verb synonyms for `dependsOn` in the S1 prompt |
| 12 | Categorizer thresholds for the 4-bit model (`support_min`, `triage_min`) | 4-bit scores true facts 0.05-0.1 lower: 4 gold `affects` facts and 3 triage labels fell just under the thresholds | Thresholds chosen on the set from step 2, golden floors re-checked, recall lost in decision 51 recovered without accepting negatives | done (decision 73): global `support_min` stays 0.5 (the 4-bit categorizer's AUC on real prose is 0.50-0.67, so no threshold buys precision there); `affects` 0.35 in the golden domain; `triage_min` 0.65 for 4-bit engines. Golden: recall 0.810 -> 0.889, precision 0.949, triage coverage 0.685, CQs 22/25 |
| 13 | **Visual dashboard to check a built ontology** (user request, 2026-11-13): a local, read-only page over a store: schema (classes, predicates, sources), entity graph with each fact's quote and source, refused candidates and merge proposals by reason, `check-graph` and `contradictions` results, competency questions pass/fail | Checking an ontology today means reading JSON from the CLI or MCP; a reviewer needs to see the graph, its evidence and its gaps at a glance | Opens on the stores of `examples/software-gold50` and the second real-data trial; every node and edge links to its verified quote; nothing writes to the store | done (decision 62): `owler dashboard`, built on the golden set and both real-data stores; refresh after every CLI write (decision 63) |
| 14 | **Split the read context from the write engine** (review A1, A2, A3, A6, A8): `Store` (config, schema, connection, embedder) for readers, `Engine` = write path over a `Store`; `evidence.py` holds `locate_quote` and blob verification; stateful commit steps (`resolve -> gate -> support -> write`) shaped like `pipeline.Filter`; `doctor` checks in `doctor.py`; dashboard refresh after MCP review writes too | Read-only commands (`mcp`, `dashboard`, `search`) build the whole write engine and execute the domain's `mappers.py`; `commit` is 128 lines and only testable through a store | No reader imports `Engine`; `owler mcp` and `owler dashboard` run with a `mappers.py` that raises on import; golden replay unchanged | done (decision 65) |
| 15 | **One threshold resolver with its source** (review A4, A5): `effective(kind, class_or_predicate) -> (value, source)` over store config, models profile, env and `schema.yaml`; roles kept as `EngineSpec` on `Config` instead of `llm_*`/`discover_*` fields | Five places set thresholds and two classes are called `Thresholds`; step 12 needs one place for the tuned values | `doctor`, `report` and the dashboard print each effective threshold and where it came from; golden replay unchanged | done (decision 66); roles as `EngineSpec` only in part (`Config.for_role`) |
| 16 | **Versioned store and snapshots** (review A7): `meta.store_format` + ordered migrations; snapshot manifest (`owler_version`, `store_format`, `schema_version`); `import-parquet` refuses newer, migrates older | Upgrades are ad-hoc `ALTER ... IF NOT EXISTS`; a snapshot only checks `embed_dim` | A store and a snapshot made at `v0.3.0` open and import at HEAD; a newer format is refused with exit 3 | done (decision 67) |
| 17 | **SemVer, changelog, tags** (review sections 2, 3, 5): contracts listed (CLI, `--json`, exit codes, MCP, `schema.yaml`, profile, store, snapshot, cache keys); one version source (hatch dynamic); `CHANGELOG.md` in Keep a Changelog layout backfilled `v0.1.0`-`v0.4.0` with decision numbers; local tags; AGENT.md rule "a closed decision adds a line under Unreleased"; prune `open-questions.md` | Version is 0.1.0 after 64 decisions, some breaking (52); nothing says what changed for a user | `owler --version` works; Owler ingests its own `CHANGELOG.md` with no invented keys and stable `Release` keys; tags pushed only on the user's go | done (decision 68): tags `v0.1.0`-`v0.5.0` local |
| 18 | **Smaller test footprint** (review T1-T5): one session `golden_store` fixture + `golden_copy`; `--no-checks` for refresh-logic tests; one subprocess per process-level contract; rule "parsers and filters as functions, e2e asserts on the shared store"; remove `examples/software/` and fix the docs that cite it | The golden store is built twice; 30 s offline suite; dead fixture with stale docs | Offline suite under 15 s with the same assertions; one golden build per run | done (no decision: tests and docs only): one golden build (session fixture, writers on copies), MCP review tools in-process, two tests trimmed, `examples/software/` removed: 30 s -> 21 s, same assertions. The 15 s target was not reached: the post-write refresh now keeps the page's mode (decision 69); what remains (gold evaluation, one full dashboard build, process-level tests) are real checks. 64 tests in about 22-25 s |
| 19 | **Lint and a pre-commit gate** (review T6): `[tool.ruff]` rules with `B008` ignored; blind excepts fixed or commented; local hook running `ruff` + offline `pytest` | 51 ruff findings with no config; nothing runs the suite before a commit | `ruff check` clean; hook installed and documented in README | done (decision 70) |
| 20 | **A coding agent as extractor** (user direction, 2026-11-14): engine kind `agent`, Haiku subagents answer the S1 prompts | Local models reach 0.28-0.55 precision on real prose; Haiku 0.97 on the same prompts, with no server to run | Agent mode shipped; a clear rule for decisions stated in the future tense; blind second-trial run with Haiku; then the default profile and the golden cache switch to it | doing: agent mode (decision 74); default profile, future-tense rule and golden re-record (decision 75); blind second-trial run next |
| 21 | **Structured sources** (user direction, 2026-11-16): rows to facts without Python, databases through a connections profile, tables in the golden demo | Prose extraction was the only path without writing a mapper; a team's tables (owners, members, services) are the facts prose only hints at | A `map:` covers keys, literals, links and dates; `ingest-db` reads SQLite/DuckDB/Postgres/MySQL read-only with re-verifiable evidence; golden S0 recall stays 1.00 with the tables | done (decisions 80, 81); Postgres/MySQL untested. Next: draft a `map:` from a database's catalog (tables, foreign keys) the way `--discover` drafts a schema; free-text columns to S1 with the row's key as subject |
| 22 | **Optional categorizer, local setup on demand** | A first user should not need a second model server to start | `owler categorizer setup` only acts when none answers | done (decision 82) |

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
| S3 | **Impact analysis** before a change | "What depends on X? Which issues affect it?" | `dependsOn`, `affects` recall | partial (cq20/24/25 fail) |
| S4 | **Issue triage** | Classify a new issue and link it to components | Categorizer triage | partial (coverage 0.685) |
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
