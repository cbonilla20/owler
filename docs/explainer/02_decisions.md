# Owler: design decisions and objections

> The full numbered log is `docs/decisions.md` (82 entries for Owler 0.6.0). This file explains the choices that need the most defence.

## 1. The decisions in one table

| Concern | Chosen | What it buys | Main alternatives |
|---|---|---|---|
| Who writes facts | A deterministic gate. Models only propose | A model error cannot reach the store | Let the LLM write, then review later |
| Proof | Verbatim quote + anchor + hash, rechecked on demand | Any fact can be audited from source bytes | Store model confidence only |
| Schema change | Propose-only. `schema.yaml` is edited by a person | No schema drift during ingest | Auto-evolve the schema |
| Store | One DuckDB file + Parquet snapshots | ACID, columnar queries, one file, portable export | SQLite + sqlite-vec, Postgres + pgvector |
| Graph view | rdflib built on demand; SHACL on the 1-hop delta | Simple, no second store to sync | pyoxigraph, validate the whole graph |
| Extractor | A coding agent (Haiku via `claude -p`) behind the same JSON schema; local models stay as engines | Precision on real prose (0.97 vs 0.28); no server to run | A local model only; subagents launched by hand |
| Categorizer | Optional: Decision-2.0-Sol-2B 4-bit behind an HTTP runner, set up on demand | Ranking scores for support and triage, when wanted | Always required; the extractor's own confidence |
| Tables and databases | A declarative `map:`; read-only connections in a user profile; a row snapshot as evidence | Rows to facts with no Python; facts re-verify offline | A Python mapper per table; live reads at query time |
| Versions | SemVer on public contracts, a versioned store with migrations, a changelog Owler can ingest | Upgrades that never silently break a store | Ad-hoc `ALTER TABLE` |
| Non-facts | A `modality` label on each fact | Removes negated and hypothetical facts | Rely on the support check only |
| Language | Python first, small typed interfaces | Fast agent feedback; native deps underneath | Rust for hot paths |
| Agent access | CLI `--json` + read-only MCP, same answers | One surface for people and agents | A separate UI path |
| Tests | End-to-end only, plus one opt-in live test | Short feedback loops for agents | Many unit tests |
| Categories | Owler core schema + small domain packs; each source lists its predicates | Reuse across domains; a small prompt for a small model | One large schema per domain; every predicate in every prompt |
| Diagrams in documents | Parsed by rules (S0); hidden from the extractor | Exact names and structure; no guessed dependencies | Let the extractor read diagram code |
| New categories | Discovery run with a larger model; its output reaches review only | Categories come from evidence; nothing unreviewed is stored | Let the schema grow from extraction |
| Refusals that are right in substance | Reviewer correction; every check runs again | Knowledge is kept without weakening any rule | Accept as-is, or lose it |

## 2. Reasoning per decision

### 2.1 The model proposes, the gate decides
A 2B model wrote `ADR-8 supersedes ADR-7` and `ADR-6` (an ADR that does not exist), each with a quote from an unrelated line.
Two checks stopped it: the quote must exist, and a classifier must agree that the quote states the fact.
- **Cost:** recall. Every refused candidate is a possible lost fact.
- **We give up:** the speed of letting a model write freely.
- **Mitigation:** refused items stay in the proposal queue. A reviewer can accept a judgement rejection.

### 2.2 A quote that exists is not a quote that supports
The first live run showed this. The support check (classifier P(yes) of 0.5 or more) fixed it. It also needed the document title in the input, because a chunk such as "This decision supersedes ADR-3" never names its own ADR.
- **Cost:** about 0.1 s per call on the GPU (8 s on CPU).
- **Limit:** the probabilities are not calibrated. The model's `calibration` field is empty. Use them to rank, not as odds.

### 2.3 Modality instead of a bigger model
Qwen3.6-35B accepted `Auth proxy dependsOn MCP server` from "would have depended ... but will not be built." A `modality` field in the extraction schema fixed it for both models, with no schema change and no extra call.
- **Measured:** S1 precision on the first fixtures went from 0.95 to 1.00. Recall did not drop.
- **Limit:** the label comes from the same model. A model that mislabels a negation still leaks it. The negatives file measures this.

### 2.4 DuckDB and Parquet
The first draft used SQLite with sqlite-vec. DuckDB replaced it at the owner's direction.
- **Buys:** columnar scans for analysis, `FLOAT[n]` vectors, one file, Parquet snapshots for export and for a later move to object storage.
- **Costs:** one writer at a time. While `owler mcp` runs, ingest is refused. Search is brute force, which is fine for thousands of rows and not for millions.
- **Next step:** the `vss` and `fts` extensions, once a store passes about 50,000 chunks.

### 2.5 Roles and engines; from local models to a coding agent
Roles in `models.yaml` select engines, so a model swap is one line. The config uses a fixed list of engine kinds. A config file cannot name a Python import path, so it cannot load arbitrary code; other harnesses come from installed packages through an entry point.
- **First choice:** local models through oMLX. Nemotron-3.5-Bolt-E4B matched Qwen3.6-35B on the fixtures and became the default (decision 61).
- **What changed it:** real prose. Nemotron's precision was 0.28 to 0.53 on two real projects. Claude Haiku reached 0.97 on the same prompts (decision 74). Haiku became the default extractor and discoverer (decision 75).
- **Cost of the first agent path:** subagents launched from an Opus session cost about ten times the Haiku answers themselves (79 % of the bill was the orchestrating session). The headless harness makes one tool-less `claude -p` call per batch: $0.03 for the 20 golden ADRs (decision 78).
- **Costs:** the documents go to a provider. Each project decides that. The local engines stay in the profile for material that must stay on the machine.

### 2.5b Rows are not prose
A Python mapper per table was the only path for structured data. A `map:` block now turns rows into facts (decision 80), and a connections profile says where the databases are (decision 81).
- **Buys:** a data owner can add a table without code. The quote of a table fact is its `"column": value` pair, so it re-verifies like prose. Table rows and ADR prose meet on the same entities ("which team owns what ADR-10 changes?").
- **Costs:** a database read is a snapshot. Fresh data needs a new `ingest-db`, and the old facts stay until reviewed. Postgres and MySQL are not tested yet.
- **Rejected:** live reads at query time. They would break the promise that every fact re-verifies offline.

### 2.5c An optional categorizer
The categorizer needs its own model and server. A first user should not need either. Without it, the support and triage checks are skipped and reported as not measurable, never as passed. `owler categorizer setup` prepares a local one only when asked and only when none answers; it never runs the model folder's Python without `--trust-remote-code` (decision 82).

### 2.6 Hybrid key policy
Machine ids (`#12`, `PR#7`, `ADR-7`, SHAs) are strict: a key that does not match its pattern is quarantined as `bad_key:<Class>`. Human handles are loose: they are normalised (NFC) and match a wide Unicode pattern.
- **Why:** a malformed machine id is almost always a mapper bug. A handle with an accent is a person.
- **Limit:** a reviewer cannot accept a `bad_key`. Fix the data or the mapper.

### 2.7 End-to-end tests only
Agents wait for tests. Unit tests of internals grew faster than they protected anything. The suite exercises the real paths on the gold dataset (93 tests, about 20 seconds, one golden build per run), parsers and filters are tested as functions, and the live check is a separate, opt-in test. A pre-commit hook and a minimal Linux CI run the same suite.
- **We give up:** fast localisation of a failure. An e2e failure says what broke, not always where.

## 3. Cross-cutting risks

| Risk | State |
|---|---|
| Mapper code runs unsandboxed | Accepted. Only the owner writes mappers today |
| `trust_remote_code` for Sol | Explicit opt-in per engine. The model folder was read: no network, subprocess, eval or pickle use |
| SQL and SPARQL from agents | `owler sql` allows one SELECT and blocks file access. SPARQL `SERVICE` is refused |
| Key leakage | The model key is sent only to loopback hosts unless `OWLER_ALLOW_REMOTE=1` |
| Documents sent to a provider | The `claude-agent` and `m4-omlx` profiles send prose to Anthropic. `doctor` and the README say so; local engines remain |
| Database credentials | Only through environment variables (`dsn_env`); a `dsn` in the file is refused; every connection opens read-only |
| Metrics on small fictional data | Reported next to every number. Real-data runs are open |
| One annotator for the gold | No agreement score. Debatable labels are listed in the dataset README |

## 4. Objections, with answers

**O1. "A regex and a few rules would do. Why a model at all?"**
For tables, they do. S0 is exactly that, now with table maps, and reaches recall 1.0 on 367 facts. Prose is different: `supersedes` appears in three styles, `dependsOn` in many words, and in Spanish. The extractor recovers 0.89 of 63 prose facts with no false one. A rule set for the same text would be longer than the schema.
*Valid if:* a rule set reaches the same recall on held-out ADRs.

**O2. "The gold set is made by the same people who build the engine."**
True. There is one annotator and no agreement score. The negatives and the oracle run reduce the risk: they test that the gold passes the gate and that leaks show up. They do not replace a second annotator.
*Valid if:* a second person labels a sample and agreement is low.

**O3. "0.96 precision on 54 issues and 20 ADRs says nothing."**
Correct. The set is small and fictional. The README of each domain says so, and the floors are regression guards. The real claim is narrower: the gate keeps wrong facts out, and each fact can be audited.
*Valid for:* any claim about performance on other repositories.

**O4. "The classifier's probabilities are not calibrated, so the 0.5 floor is arbitrary."**
Yes. The floor is a ranking cut, chosen from measured scores (true facts near 0.9, hallucinations 0.04 to 0.09 when the title is in context). AUC 0.906 on the gold measures separation, not calibration.
*Valid if:* a score of 0.52 and 0.48 behave the same. The gold shows a few true facts below 0.6.

**O5. "One writer means this cannot scale."**
It cannot, today. The design keeps the option: time-sortable ids, namespaces, idempotent ingest, Parquet snapshots and OpenAI-compatible endpoints. Nothing for multi-writer exists.
*Valid for:* any team larger than one machine.

**O6. "Why not let the model edit the schema when it sees a new relation?"**
Because the schema is the contract that SHACL, the competency questions and the tools depend on. Auto-evolution lets one bad chunk change what every other fact means. Proposals keep the change visible and reversible.

## 5. Recommendations

1. Done for two real projects: Haiku as extractor (precision 0.97 on the first). Next: the blind second-trial run with Haiku through the harness.
2. Add a second annotator for a sample of the gold.
3. Record `affects` and `dependsOn` misses by phrasing, and try a second extraction pass for them.
4. Add `vss` and `fts` when a store passes 50,000 chunks.
5. Draft a `map:` from a database catalog (tables, foreign keys) the way `--discover` drafts a schema; test Postgres and MySQL against real servers.
