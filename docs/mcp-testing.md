# Testing Owler's MCP server from Claude Code

The server is verified over stdio with a scripted client, launched exactly as Claude Code launches it (project root as the
working directory, minimal environment). It has not yet been driven by a real Claude Code session; this page is the plan for that.

## 1. Build the store the server reads

```
uv run owler demo --offline        # about 2 s, no model servers; 153 entities, 486 assertions from examples/software-gold50
```
`--offline` uses recorded model answers and hashing embeddings. For real embeddings and live model calls use `uv run owler demo`
(needs the servers of your models profile up, see `owler doctor`, and their key in `.env`; `--live` re-runs every generator call, about 5 minutes).
The store is `~/.owler/demo/owler.db`, the `demo` ontology of the workspace. The committed server opens it per tool call,
so rebuilding works while it runs; a one-store server (`owler -w demo mcp`) must be stopped first (DuckDB allows one writer).

## 2. Register the server

Project scope: `.mcp.json` at the repo root is already committed:

```json
{ "mcpServers": { "owler": { "command": "uv", "args": ["run", "owler", "mcp"] } } }
```
This serves every ontology in `~/.owler`: the agent calls `owler_ontologies` first, then passes `ontology` to the other
tools. Use `["run", "owler", "-w", "demo", "mcp"]` for one ontology with its `find_<class>`/`get_<class>` tools.
Approve the project server in `/mcp`. Remove `OWLER_HOME` from this checkout's `.env`, or it pins the server to one store.

From another directory (user scope):
```
claude mcp add owler -- uv --directory /path/to/owler run owler mcp
```
For the review tools add `--allow-review` at the end (the store then opens read-write: no other process can use it).

## 3. What you should see

`/mcp` lists `owler` as connected with **23 tools**:

| Tool | Use |
|---|---|
| `owler_search(text, cls?, k?)` | alias + vector + text search; each hit says how it matched (`via`) |
| `owler_entity(ref, cls?, as_of?)` | an entity with every fact and its verbatim evidence |
| `owler_evidence(assertion_id, context_chars?, scope?)` | one fact's quotes and anchors, re-verified against the stored source; `context_chars` (e.g. 600) adds the text around the quote, `scope="section"` its whole section, `scope="document"` every section of the source |
| `owler_lineage(ref, predicate?, with_text?, as_of?)` | the whole `supersedes` chain (newest first) with each node's status, what replaced it and its verified document text, in one call |
| `owler_sparql(query_text, as_of?, limit?)` | SPARQL over the accepted graph (`o:`, `rdf:`, `rdfs:`, `xsd:`, `prov:`, `dcterms:`, `schema:` prefixes; facts are also `prov:Entity` linked to their quote and source); `SERVICE` is refused |
| `owler_report(source?, examples?)` | ingestion report: accepted S1 facts with quote and file, refused candidates by reason with examples, hints (schema fit, paraphrased quotes, invented identifiers, low yield) |
| `owler_check_graph(limit?)` | full-graph SHACL check: conflicts on one-value predicates, missing required predicates, shape breaks. Read-only |
| `owler_contradictions(limit?)` | facts another document denies, facts only a replaced document states (with what the newer one says), one-value conflicts; quotes on both sides. Read-only |
| `owler_competency()` | runs the domain's competency questions |
| `owler_proposals(kind?, limit?)` | pending quarantine / merge / schema items |
| `owler_schema()`, `owler_stats()` | classes and predicates; counts |
| `find_<class>`, `get_<class>` | generated from `schema.yaml` (person, issue, pullrequest, commit, decision, component) |
| `owler_review_show/accept/reject` | only with `--allow-review` |

## 4. Prompts to try, and what a correct answer looks like

| Ask Claude | Expect |
|---|---|
| "Which storage layer did we choose, and why? Cite the source." | Ideally one `owler_lineage` call; names ADR-10 (DuckDB) superseding ADR-7 (SQLite) superseding ADR-3 (PostgreSQL); every claim has a quote; the "why" covers each step (offline work for ADR-3 → ADR-7; columnar scans, vectors, portable files for ADR-7 → ADR-10) and the rejected alternatives (Postgres + pgvector, LanceDB) |
| "What does ADR-7 supersede?" | `ADR-3`, with the quote "This decision supersedes ADR-3." |
| "Which issues has no pull request or commit fixing them?" | One `owler_sparql` call with `FILTER NOT EXISTS`; a list of issue keys |
| "Why did we pick it?" | `owler_lineage`, or `owler_evidence` with `scope="document"`; the reasons are quoted from the verified source text, not read from the file system |
| "Show me how sure you are about the fact that X depends on Y." | `owler_evidence`: quote, anchor, `verified: true` |
| "What did we believe about issue #1 before 2026-03-01?" | `as_of` time travel on `owler_entity` |
| "Are there facts waiting for review?" | `owler_proposals`; counts by kind |
| (with `--allow-review`) "Reject all `low_support` proposals, reason: categorizer was right" | `owler_review_reject` per item, each with a `note` |

Things that must **not** work (these are the guard rails): there is no tool to ingest or edit facts; `SERVICE` in SPARQL is
refused; without `--allow-review` the review tools are absent.

## 5. Troubleshooting

| Symptom | Cause / fix |
|---|---|
| Server fails to start, "database is locked" | Another owler process holds the store (a second `owler mcp`, `ingest`, or `demo`). Stop it |
| "no database at ~/.owler/demo/owler.db" | Run `uv run owler demo --offline` first |
| Tools list is empty, `uv: command not found` | Claude Code does not see `uv` on its PATH; use the absolute path to `uv` in `command` |
| Search returns odd hits | An offline store uses hashing embeddings (surface similarity only). Build with `uv run owler demo` for real embeddings |
| Answers lack quotes | They should not: report it as a bug. `owler verify` re-checks every quote against the stored source |
