# Changelog

What changed for a user of Owler, per version. The reasons and measurements behind each line are in
`docs/decisions.md` (and `docs/environment/decisions.md` for runtime choices); the number in brackets is the decision.
Versioning rules and the public contracts they cover: `docs/versioning.md`. Layout: Keep a Changelog, so Owler can
ingest this file itself (decision 56).

Versions 0.1.0 to 0.4.0 were tagged afterwards on the commits that closed each day of work; the package metadata in
those commits still says 0.1.0.

## [Unreleased]

### Added
- The technical explainer is online at https://cbonilla20.github.io/owler/explainer/owler.html (GitHub Pages) (decision 115).

### Changed
- Documentation for a public audience: the README walks the architecture step by step, the explainer covers 0.7.0 (rendered files, buckets, workspace, consolidate), and both say the models are the user's choice: Owler fixes each role's contract, the named models are the ones measured. New `CONTRIBUTING.md`, `SECURITY.md` and `CODE_OF_CONDUCT.md` (Contributor Covenant), issue forms for bugs and feature requests, and a pull request checklist; package metadata (licence, URLs, classifiers) (decision 114).

### Fixed
- `examples/software-gold50/check_gold.py` crashed in the S0-only and oracle runs since decision 102; it runs again (oracle: 30 of 30 questions) (decision 114).

## [0.7.0] - 2026-12-20

### Added
- Rendered sources: `format: pdf | xlsx | docx | pptx | html | email | subtitles | image | audio`. Each file is converted to text by a pinned converter and ingested like markdown or CSV, so quotes, `verify` and the gate work unchanged; the original is kept and the converter recorded. Evidence shows `location` (page, `sheet!row, column`, slide, time range); charts in Word and PowerPoint files are read as tables of their data; `ocr:` reads scanned PDF pages with Tesseract; audio and video go through a new `transcriber` role (Whisper). New `email` schema pack with header facts. `owler ingest DIR` without `--kind` routes files by the schema's `route:` globs, then by file type, and lists what it skipped. New extras `owler[docs]` (PDF, Excel) and `owler[asr]`; `owler doctor` checks the converters (decision 111).
- Ingest and discover files that live in a bucket: `owler ingest s3://BUCKET/PREFIX/ --kind K [--glob '**/*.md'] [--discover]` reads AWS S3, MinIO or any S3-compatible store (without `--kind`, objects are routed and rendered like local files) through a new `s3` connection kind in `connections.yaml` (endpoint, keys from environment variables or the AWS credential chain, the buckets it serves). The ontology stays local; each object is copied into the store, so evidence re-verifies offline, and `owler drift` compares it with the bucket. `locatedInObjectStore` values written `s3://bucket/prefix` are now checked by `owler locate` (decision 112).
- An ontology can carry its own models profile: `owler -w NAME profile install PROFILE|FILE --store` writes `~/.owler/NAME/models.yaml`, which every command on that ontology uses instead of the user's (`OWLER_MODELS` still beats it); `owler -w NAME profile remove` goes back to the user's (decision 110).
- `owler consolidate --apply` can ask an agent which names are one thing, for the classes the schema marks `merge: {agent: true}` (people under a full name, a handle and a first name): it uses the `s1_extractor` engine when that is an `agent` engine with a harness, merges the groups the agent is sure of and queues the likely ones for review; `--no-agent` turns it off (decision 109).
- The workspace: each ontology is a folder under `~/.owler/<name>/` (`OWLER_WORKSPACE` moves it), outside every project and outside Owler's checkout. `-w NAME` picks one from any folder; `owler workspace list` shows them with their schema, size and state (`locked` while a writer ingests); `owler workspace import DIR --as NAME` copies an existing store and its domain in. `owler mcp` without a store serves the whole workspace: `owler_ontologies` lists the ontologies and every tool takes an `ontology` argument; each call opens its store read-only and closes it, so the server no longer blocks ingestion (decision 108).
- `owler consolidate` is an automated clean-up step (`--apply`, or `owler ingest --consolidate`): names that are one spelling merge within a class; a parser's generic class is refined by a same-named subclass entity; pending embedding merge proposals are accepted or rejected by name rules (spelling, acronym, vendor words; numbers, negation, code names, narrower names), and the categorizer decides only the pairs the rules leave open, when P(same) >= `merge_same_min` (0.95) or <= `merge_different_max` (0.30); the rest stay pending. Every decision is an audited proposal (decision 106).
- Schema additions from the Neo4j Ontology Graph Specification: `aliases` on classes and predicates (shown to the extractor), literal ranges `integer`, `float`, `boolean` and `datetime`, `cardinality.subjects: one` on a literal range for unique values, a JSON Schema for `schema.yaml` (`src/owler/schemas/schema.json`, `owler schema --json-schema`), optional schema `id` and `name`, and `same_as` lists on predicates. `owler map draft` writes Ossie synonyms as `aliases` (decision 105).
- `owler categorizer setup` on any OS: `--backend auto|mlx|torch` (auto: `mlx` on Apple Silicon, `torch` elsewhere), `--device auto|cuda|mps|cpu`, `--torch-index` for CUDA or ROCm wheels, and `--url` (+ `--api-key-env`) to bind an existing System One server. The `torch` backend serves the original `vllm-sr/Decision-2.0-Sol-2B` with `owler/categorizer_server.py` in a throwaway uv environment; `owler categorizer status` shows what this machine would use (decision 104).
- `owler consolidate [--apply]`: entities S1 filed under two or more classes with the same name merge into the best supported one when every fact fits its class; entities with deterministic or reviewed facts never move; each merge is an accepted `merge` proposal with reason `cross_class` (decision 103).
- `sections: true` on a markdown source: S1 and the support check see the headings each chunk sits under; the `operations` pack gains `stageOf` (a process is a stage of a larger one) (decision 102).
- `Thing` as a domain or range means any class; the `operations` pack's `governs` now takes any class as its object, so a rule can govern a domain's business objects (decision 101).
- `s1:` on a source may be a list of passes (`[[a, b], [c]]`), one prompt each; the reference domain extracts rejected alternatives (`rejectsAlternative`) in a pass of its own, with cq30 (decision 97).
- `ossie: true` with the `semantic_layer` pack: an Apache Ossie model file ingested as a source (datasets, fields, metrics, joins, synonyms), each fact quoting the model's line (decision 95).
- Agent question battery: `questions.yaml` in a domain (10 for the reference domain), `owler questions run --cmd ...` (an agent answers, with or without the Owler MCP tools) and `owler questions score` (correctness, forbidden names, verified citations, tokens) (decision 94).
- `owler map draft --from model.ossie.yaml`: classes, keys, links, literals and `format: sql` sources with `map:` drafted from an Apache Ossie semantic model, or with `--from-db` from a SQLite or DuckDB catalog (tables, primary and foreign keys), for review (decision 93).
- Schema pack `locations` and `owler locate` / MCP `owler_locate`: where an entity lives (tables, repo paths, pipelines, object stores, semantic models), with tables checked against the connections profile and repo paths against git; internal only (decision 92).
- `authored: true` sources (origin `authored`) and `format: yaml`: curated entries win over extraction on one-value predicates, and conflicts go to review as `contradicts_authored`; `check-graph` flags string literals that name another entity (`literal_names_entity`) (decision 91).
- Glossaries: schema pack `glossary`, `glossary: true` on a markdown source (terms, definitions, other names with language and code flags), `glossary: true` on a class makes `check-graph` list entities with no glossary entry; `owler_entity` shows aliases (decision 90).
- `format: code` sources and `owler ingest-git REPO --files GLOB --kind K --commit REF`: a repository's files at a pinned commit; evidence shows `path:lines @ commit` and re-verifies against that commit; `drift` compares with HEAD (decision 89).
- `owler drift` and MCP `owler_drift`: facts whose quote is gone from the file, table or repository they came from, and new items not ingested yet; ingest runs record each source's origin; the dashboard's Checks tab shows it (decision 88).
- `owler pack --max-tokens N`: a context pack (markdown + JSON-LD) of the most central entities, their facts and one quote each, under a token budget, also per audience; MCP resource `owler://<domain>/<visibility>` (decision 87).
- `visibility` (`public`, `customer`, `internal`) and `profiles` on classes, predicates and sources in `schema.yaml`; `owler mcp --visibility customer --profile NAME` serves only what that audience may see, tools included (decision 86).
- `owler path A B` and MCP `owler_path`: the shortest chain of facts between two entities, each step with its quote; `owler entity` / `owler_entity` accept `predicates`, `classes` and `depth` (a filtered neighbourhood) (decision 85).
- Schema pack `operations` (`extends: [core, operations]`): Process, Step, Role, Rule, Capability, System and their verbs; `steps: true` on a markdown source reads numbered lists under a "Process: <name>" heading as ordered steps; competency questions accept `ordered: true`; reference fixture `examples/operations-mini` (decision 84).
- Verb metadata in `schema.yaml`: `inverse` (the reverse reading's name), `cardinality` (`objects`/`subjects`: `one` or `many`, enforced by the gate, `check-graph`, `contradictions` and merges) and `reason`; `owler schema` prints every verb with them; `owler_entity` names the inverse of incoming facts (decision 83).

### Changed
- Reference domain (`examples/software-gold50`): ADR sections now see their document's title (`sections: true`), and the `affects`, `supersedes` and `rejectsAlternative` descriptions cover implicit statements (introduces/removes, "instead of", "we could have X instead"). Golden S1 recall 0.901 -> 0.958 at precision 1.00; the recorded cache was re-recorded (decision 113).
- **Breaking:** the default store is `~/.owler/default` instead of `./.owler`, and `owler demo` builds `~/.owler/demo` instead of `./.owler/demo`. `--home DIR` and `OWLER_HOME` work as before (`--home X demo` still builds `X/demo`). To keep an old store, `owler workspace import .owler/demo --as demo` (or keep passing `--home`); drop `OWLER_HOME=.owler` from a project's `.env` to use the workspace (decision 108).
- A predicate a domain redefines keeps the inherited domain and range next to its own (and says both readings in its description), instead of hiding the pack's; `replace: true` keeps the old rule (decision 100).
- `owler questions score` counts only double-quoted passages as citations (not code spans or prose between mispaired quotes); `run` records cost and turns; first baseline recorded: 9/10 with Owler vs 5/10 without (decision 99).
- A pack's `inverse` name gives way to a predicate the domain defines under that name, instead of refusing the schema (decision 98).
- `dependsOn` (core and the reference domain) lists its verb synonyms (relies on, calls, waits for, reads from); the S1 prompt changed, so recorded answers miss once; the reference cache is re-recorded: recall 0.905, CQs 25/29 (decision 96).
- **Breaking:** store format 3 (`alias.lang`, `alias.code`). A store made by 0.6.0 opens for writing as before (it is migrated on open); a read-only command on it asks for `owler migrate` once (decision 90).

### Fixed
- Ingestion stopped with a `KeyError` when the categorizer refused one support question (for example `max_length_exceeded` on an over-long chunk). That fact now skips the support check, as with no categorizer, and the run counts it in `support_check_skipped`.
- The MLX categorizer server started by `owler categorizer setup` (and `scripts/serve-categorizer-mlx.sh`) is now Owler's `categorizer_server_mlx.py` instead of the model folder's `mlx_decision.py` server: a bounded MLX cache cleared after every request, an 8 GB memory budget (`--max-memory-gb`; exits with code 75 when over), an idle timeout (`--idle-timeout`, 1800 s; exits 0, `setup` restarts it), at most 256 questions and 4 MB per request, and memory figures in `/health`. One server had grown to 27 GB over four days; under the new policy it stays at about 1.7 GB (decision 107).
- Accepting a merge failed whenever the removed entity was the subject of a fact (DuckDB cannot update a foreign-key column a row with evidence uses); those facts now move as copies that take over their evidence (decision 103).
- `owler dashboard` pages were blank since decision 105: the graph code read a constant before declaring it, so the script stopped before drawing any tab. A test now renders the page in headless Chrome (skipped where none is installed) (decision 105).

## [0.6.0] - 2026-11-16

### Added
- Tabular sources without Python: a `map:` block on a `csv`, `json` or `sql` source turns each row into facts (keys, literals, links, dates); each fact quotes its `"column": value` pair and re-verifies (decision 80).
- Databases: `format: sql` sources with a `query`, a connections profile (`owler connections init`, `owler connections list --check`; SQLite, DuckDB, Postgres, MySQL; credentials from environment variables only) and `owler ingest-db CONNECTION` (read-only, rows stored as a snapshot) (decision 81).
- The reference domain has a team database (`data/team.sql`): `demo` and `smoke` ingest it, with 45 gold facts and four competency questions that join it with the issues and ADRs (decision 80).
- `owler categorizer status|setup|stop`: the categorizer stays optional; `setup` finds or downloads the 4-bit MLX model, starts its runner and binds it in `models.yaml` when none answers (Apple Silicon, `--trust-remote-code`) (decision 82).
- `owler smoke --record` asks an `agent` engine's harness for the answers it needs (decision 82).
- `owler profile list` and `owler profile install NAME`: the shipped models profiles, and a copy of one as `~/.config/owler/models.yaml` (decision 79).
- The wheel ships `profiles/` and the reference domain `examples/software-gold50`, so `owler smoke`, `owler demo` and the default domain work after `uv tool install` without a checkout (decision 79).
- `harness` on an `agent` engine in `models.yaml`: `owler ingest` (and `--discover`) answers the prompts it still needs itself, one headless coding-agent call per batch, in parallel, and reports tokens, cost and time under `agent`; `claude-code` (`claude -p`, no tools) and `command` (any CLI from a template) are built in, other harnesses register under the entry point group `owler.harnesses`; each call is logged to `<home>/agent-runs/*/run-log.jsonl` (decision 78).
- `owler agent prompts --discover` tells the agent what discovery mode is for: report every relation or kind the schema lacks as `other` / `Other` (decision 76).
- Engine kind `agent` and `owler agent prompts` / `owler agent answers`: a coding agent (Claude Code subagents on Haiku, `profiles/claude-agent.yaml`, skill `.claude/skills/owler-agent-extract`) answers the S1 prompts instead of a model server; `ingest` replays its answers through the same checks (decision 74).
- `shape: definition` on a string predicate in `schema.yaml`: model-proposed definitions that are not shaped like one ("X is ...", or text under a heading naming X) are refused as `not_a_definition` (decision 71).
- Pinned lint rules and a pre-commit hook (`git config core.hooksPath scripts/hooks`) running ruff and the offline tests (decision 70).

### Changed
- **Breaking:** the S1 output schema lists only the classes in scope as subjects, so answers recorded before miss once; the golden cache is re-recorded (precision 1.00, recall 0.889, CQs 24/29) (decision 80).
- `profiles/m4-omlx.yaml`: the Haiku engine answers headlessly during ingest (`harness: claude-code`) (decision 82).
- `doctor` reports the agent harness, the connections profile, and how to set up a categorizer when none is configured (decisions 81, 82).
- README: an Install section with the requirements of each profile; `doctor` and the S1 error point at `owler profile install` instead of the checkout's `profiles/` (decision 79).
- The agent's `TASK.md` asks it to parse its answers file as JSON before replying (one hand-written answer was missing a closing brace in the second real-data trial) (decision 74).
- **Breaking:** the S1 prompt changed, so answers cached or recorded with the previous prompt no longer match: re-record a domain's `s1_cache.jsonl` (`owler agent prompts` + `answers`, or `demo --live` with a local model) and expect a re-ingest to ask again (decision 75).
- **Default extractor:** `profiles/m4-omlx.yaml` binds `s1_extractor` and `s1_discoverer` to the Haiku agent; the S1 prompt counts a decision stated in the future tense as factual; `examples/software-gold50` is re-recorded with Haiku (precision 1.00, recall 0.825, CQs 20/25); `eval` lists `categorizer_auc` under `not_measurable` when no wrong candidate reached the categorizer (decision 75).
- `profiles/m4-omlx.yaml`: `triage_min` 0.65 for the 4-bit categorizer engines (was 0.70); the golden domain's `affects` has its own `support_min` 0.35. Golden set: S1 recall 0.810 -> 0.889, triage coverage 0.611 -> 0.685, CQs 22/25 (decision 73).
- A failed competency question in `owler cq` and `smoke` lists every `missing` and `extra` row; `got`/`want` stay cut at 10 (roadmap step 11).
- The dashboard refresh after a write keeps the page's mode: a page built with `--no-checks` stays fast (decision 69).

### Fixed
- `eval` with a profile whose categorizer is kind `none` (`profiles/claude-agent.yaml`) reports the categorizer and triage floors under `not_measurable` instead of failing (decision 78).
- `ingest --discover`: the subject of a candidate can be class `Other` too, so a process, role or business object found as a subject is reported with its kind; cached discovery answers are asked again (decision 77).


## [0.5.0] - 2026-11-13

### Changed
- **Breaking:** the store format is versioned (format 2). Read-only commands, MCP included, refuse a store from an older Owler with exit 3 until `owler migrate` runs once; any write command migrates too (decision 67).
- Read-only commands (`mcp`, `dashboard`, `search`, `stats`, ...) open the store without loading the domain's `mappers.py` or any model client (decision 65).
- `contradictions` uses the document entity recorded at ingest instead of running the domain's mapper (decision 65).
- `doctor`, `report` and the dashboard show every threshold in effect and where its value came from (decision 66).
- The version has one source, `owler --version` prints it, and `doctor` reports it (decision 68).

### Added
- `owler migrate`, and a `manifest.json` in every Parquet snapshot; `import-parquet` refuses newer snapshots and upgrades older ones (decision 67).
- `owler mcp --dashboard PATH` (or `OWLER_DASHBOARD`): review decisions made over MCP refresh the dashboard too (decision 65).
- This changelog and `docs/versioning.md` (decision 68).

### Fixed
- A refused `low_support` fact on a predicate with its own `support_min` could not be accepted on review (decision 66).

## [0.4.0] - 2026-11-13

### Added
- `owler dashboard`: one self-contained, read-only HTML page per store with the graph, every quote re-verified, the schema, refusals and checks (decision 62).
- `--dashboard PATH` / `OWLER_DASHBOARD` on writing commands and `dashboard --if-needed` keep the page current (decision 63).
- Per-predicate `support_min` in `schema.yaml` (decision 64).

### Changed
- Support questions for predicates without a `verb` read as sentences (decision 64).

### Fixed
- Drawn box-and-arrow diagrams are no longer parsed as folder trees (decision 64).
- A reasoning model that spends its whole token budget thinking is a bad output for that chunk, not a crash (decision 61).

## [0.3.0] - 2026-11-12

### Changed
- **Breaking:** machine setup is a models profile (`~/.config/owler/models.yaml`, `OWLER_MODELS`; templates in `profiles/`). torch and mlx moved to the extras `owler[torch]` and `owler[mlx]`; `embed_provider: omlx` is now `openai` (the old name is still read) (decision 52).
- Embedding joins skip code-like and sibling names; per-class `merge` policy in `schema.yaml` (decision 55).

### Added
- Categorizer engine kind `http_systemone`, the default in the shipped profiles (decision 52).
- `chat_template_kwargs` per chat engine, e.g. to turn thinking on (decision 54).
- Changelog sources: shipped schema `changelog` and source option `changelog: true`, parsed without a model (decision 56).
- Per-source arrow rules for diagrams and the neutral predicate `linksTo` (decision 57).
- `CoListedFilter`: names a quote only lists side by side are not related (decision 58).
- `check-graph --if-needed` with a saved result and a fingerprint (decision 59).
- `owler contradictions` and MCP `owler_contradictions` (decision 60).

### Fixed
- Categorizer answers recorded with one model are never replayed for another (decision 51).

## [0.2.0] - 2026-11-09

### Added
- Key policy per class: strict machine IDs, loose human handles (decision 34).
- `owler_evidence` context and scopes, and MCP `owler_lineage` for decision chains (decisions 35-37).
- SPARQL view in PROV-O and Dublin Core terms (decision 38).
- `owler check-graph` and MCP `owler_check_graph`: the full SHACL pass (decision 39).
- `owler report`, `ingest --report` and MCP `owler_report` (decision 43).
- `owler review correct` and `owler review relabel` (decision 44).
- Core schema (`Component`, `Concept`, `partOf`, `dependsOn`, `informs`) and per-source extraction scope (decisions 45, 46).
- `owler ingest --discover` and the `s1_discoverer` role (decisions 47, 48).
- Mermaid flowcharts and folder trees are parsed, not extracted (decision 49).

### Changed
- The CLI works from any folder (decision 42).
- S1 never runs on issue text (decision 33).

### Fixed
- Quotes that drop markdown emphasis still match their source (decision 50).

## [0.1.0] - 2026-11-08

### Added
- S0 mappers, S1 extraction with a categorizer, the S2 gate (structural checks and SHACL on the delta), one DuckDB store with Parquet snapshots and a SPARQL view (decisions 1-18).
- Facts labelled with `modality`; only factual ones become assertions (decision 23).
- The filter chain and role-based models (decisions 22, 24).
- The review loop: `owler review list|show|accept|reject|reject-all`, merges, an audit trail (decisions 29-31).
- MCP server, read-only unless `--allow-review` (decisions 10, 32).
- Golden dataset `examples/software-gold50` with recorded model answers for offline tests (decisions 25, 26).
