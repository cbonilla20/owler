Through the previous discussions and the introduction of the coding-agent pair model, many of the foundational pre-development questions now have concrete answers.

  

Here is the ledger of what is now **settled** versus the specific technical questions that **remain open** before writing code.

  

### Part 1: The Answers We Now Have

#### 1. Scope & Strategy: What is the system?

- **Settled:** It is **not** a monolithic domain-specific pipeline (like a dedicated git-analytics tool), nor is it a fully autonomous "black-box" ontology builder.
    
      
    
- It is a **domain-agnostic neuro-symbolic engine runtime (Owler)** operating alongside an **interactive coding agent (Claude Code)**. The engine provides deterministic storage, validation, and retrieval primitives; the coding agent handles data profiling, ETL authoring, and schema synthesis.
    
      
    

#### 2. Schema Bootstrapping: Where does the ontology come from?

- **Settled:** It is **interactive and agent-assisted**, not induced from scratch by the engine.
    
      
    
- The coding agent profiles a data directory (`owler inspect`), drafts a human-readable `domain/schema.yaml`, and compiles baseline competency questions (CQs). The user approves or tweaks this file before mass ingestion.
    
      
    

#### 3. Ingestion Strategy: How do we avoid hallucination and token burnout?

- **Settled:** Strict **System 0 (S0) $\rightarrow$ System 1 (S1) $\rightarrow$ System 2 (S2) separation**:
    
      
    - **S0 (Deterministic):** Tabular data (CSVs, database exports, git trees) bypasses neural models entirely. The coding agent writes domain mappers that convert rows and deterministic keys (`#123`, commit SHAs, serial numbers) directly into assertions at native speed.
        
          
        
    - **S1 (Neural / Heuristic):** Unstructured text and media run through a local SLM (e.g., Qwen-2.5-7B via Metal/MLX) constrained by JSON schema to extract candidate triples.
        
          
        
    - **S2 (Formal Gate):** Candidate triples are validated against SHACL shapes and Python rules before hitting the database.
        
          
        

#### 4. Schema Evolution: How does the ontology grow without breaking?

- **Settled:** **Propose-only, gated evolution**.
    
      
    
- Unmapped entities or novel relation candidates never auto-mutate the ontology. The engine routes them to a `proposals.jsonl` queue. The coding agent reviews this queue, suggests additions to `schema.yaml`, and runs the CQ test suite to guarantee zero regression on existing queries before committing.
    
      
    

#### 5. Storage & Hardware Constraints: Where does it run?

- **Settled:** **100% local, offline on Apple Silicon (M4 Max, 36 GB RAM)**.
    
      
    
- **Storage:** A single file-backed SQLite database (WAL mode) with `sqlite-vec` serves as the system of record for assertions, provenance, and vector embeddings.
    
      
    
- **Graph Projection:** In-process RDF graph (`rdflib` for ephemeral Delta-SHACL gating; `py-oxigraph` evaluated as a query view if graph traversals exceed 500 ms).
    
      
    
- **Models:** One active 7B–14B extraction model in memory at a time, keeping unified memory footprint comfortably under 20 GB to prevent OS swapping.
    
      
    

#### 6. Provenance & Truth: How do we verify facts?

- **Settled:** **Immutable evidence locators**.
    
      
    
- Every assertion is a reified quad pointing to an `evidence` record containing:
    
      
    - Content hash (`sha256` of raw source blob).
        
          
        
    - Exact coordinate anchor (`blob_sha + line/byte offset`, `page + bbox`, or `media + timestamp`).
        
          
        
    - Exact verbatim text quote for automated re-read verification.
        
          
        

### Part 2: The Critical Questions Still Open

Before coding begins, these four operational decisions must be settled:

  

#### 1. Mapper Authoring: Pure Python or Declarative YAML?

- **The Question:** When Claude Code inspects tabular data, should it write executable Python scripts (`domain/mappers.py`) or generate a declarative mapping specification (e.g., a simplified YAML DSL for column-to-predicate mapping)?
    
      
    
- **Trade-off:** Pure Python gives unlimited flexibility (regex, date normalization, custom joins) but requires running untrusted/generated code. A declarative YAML DSL is safer and easier for the engine to optimize, but hits walls when data needs non-trivial transformation.
    
      
    

#### 2. Shape Generation: Auto-Compiled vs. Hand-Crafted SHACL?

- **The Question:** Does the engine compile `domain/schema.yaml` into SHACL (`shapes.ttl`) automatically under the hood, or does the coding agent explicitly author both?
    
      
    
- **Trade-off:** Auto-compiling schema declarations into basic node and property shapes (types, allowed predicates, basic cardinalities) keeps `schema.yaml` as the single source of truth. Authoring SHACL directly allows much richer expressivity (cross-property comparisons, regex value constraints), but introduces duplication.
    
      
    

#### 3. Unkeyed Entity Resolution: How are fuzzy identities resolved?

- **The Question:** When two documents mention similar entities without an S0 primary key (e.g., _"Acme Corp"_ in Doc A and _"Acme Corporation, Inc."_ in Doc B), what triggers a merge?
    
      
    
- **Trade-off:** Setting a hard cosine-similarity threshold in `sqlite-vec` causes silent false merges. Punting every candidate to the human review queue causes operator fatigue. A middle-ground policy needs to be set (e.g., auto-merge above 0.95 similarity with matching aliases; queue 0.80–0.94 for agent review; treat $<0.80$ as separate entities).
    
      
    

#### 4. The Agent Tool Protocol: How is the ontology consumed?

- **The Question:** How does Owler expose the finished graph back to Claude Code or other querying agents via the Model Context Protocol (MCP)?
    
      
    
- **Trade-off:**
    
      
    - _Option A (Generic Graph):_ Expose two static tools: `execute_sparql(query)` and `vector_search(text, class)`. Simple to build, but the querying agent must know SPARQL syntax.
        
          
        
    - _Option B (Dynamic Schema-Reflective Tools):_ The engine inspects `schema.yaml` and dynamically exposes domain-specific tools (e.g., `lookup_trial(id)`, `find_adverse_events_by_severity(severity)`). More ergonomic for downstream LLMs, but requires a dynamic tool compiler in the engine.



### Distinguishing **exploratory schema work (episodic)** from **runtime data ingestion (continuous/batch)** is essential to keeping the system fast, cost-effective, and stable.

  

Schema mapping and exploration are not continuous runtime tasks. They belong to distinct lifecycle events:

  

```
[ Cold Start (Initial Dump) ] ──► [ Operational Ingestion (Frozen Schema) ]
                                                │
                                                │ (Accumulated drift or new sources)
                                                ▼
                                  [ Refresh / Evolution Event ]
```

### 1. The Three Operating Cadences

#### A. Cold Start (The Initial Dump)

- **When:** Day 0, when pointing the system at a new domain or dataset for the first time.
    
      
    
- **Who runs it:** The Human + Coding Agent (Claude Code).
    
      
    
- **What happens:**
    
      
    - **Profiling:** Claude Code inspects directory structures, sample rows, and document layouts.
        
          
        
    - **Schema Bootstrapping:** Authoring `domain/schema.yaml` (classes, predicates, namespaces).
        
          
        
    - **ETL Authoring:** Claude Code writes the deterministic `mappers.py` for structured tables and regex extraction rules for primary keys.
        
          
        
    - **Contract Setting:** Generating baseline SHACL shapes and authoring the initial 15–25 Competency Questions (CQs) as regression tests.
        
          
        

#### B. Steady-State Ingestion (Operational Runtime)

- **When:** Every time new files, git commits, or daily data drops are added.
    
      
    
- **Who runs it:** The Owler runtime engine solo (pure local compute, no Claude Code required).
    
      
    
- **What happens:**
    
      
    - **Schema is strictly frozen.**
        
          
        
    - Tabular data runs through existing `mappers.py` at native CPU speed ($0.00 token cost).
        
          
        
    - Unstructured text runs through the local 7B SLM constrained strictly to existing schema classes.
        
          
        
    - S2 runs Delta-SHACL validation.
        
          
        
    - **If novel patterns or unknown types appear:** The engine does **not** stop to re-explore or guess schemas. It commits what it understands, logs the unknown attributes or entities to `proposals.jsonl`, and moves on.
        
          
        

#### C. Refresh Events (Schema Evolution & Drift)

- **When:** Triggered only under two specific conditions:
    
      
    1. **A new data source format is introduced** (e.g., adding Jira exports when previously you only supported GitHub issues).
        
          
        
    2. **The proposals queue hits a threshold** (e.g., 50+ instances of unmapped predicates or low-density embedding clusters).
        
          
        
- **Who runs it:** The Human + Coding Agent (Claude Code).
    
      
    
- **What happens:**
    
      
    - The agent analyzes `proposals.jsonl` and samples of the new source format.
        
          
        
    - Proposes an incremental delta to `schema.yaml` (e.g., adding a new class or relation).
        
          
        
    - If a new tabular format was added, the agent writes a new parser function in `mappers.py`.
        
          
        
    - Runs `pytest cqs/` to ensure the schema update doesn't regress existing query contracts.
        
          
        
    - Migrates the unmapped quads from quarantine into the accepted SQLite graph.
        
          
        

### Why This Separation Matters

1. **Deterministic Cost and Speed:** Ingesting 10,000 documents under a frozen schema requires only local SLM inference and compiled Python/Rust parsers. You aren't paying an agent or frontier model to constantly ask _"what does this column mean?"_
    
      
    
2. **Preventing Schema Thrashing:** An ontology that mutates dynamically with every incoming document rapidly collapses into near-synonyms (`created_by`, `authored_by`, `written_by`). Freezing the schema between refresh events guarantees stability.
    
      
    
3. **Auditability:** Schema changes are version-controlled git commits in `domain/schema.yaml` generated during deliberate refresh events, rather than silent side-effects of an ingestion pipeline.



### settling on the right storage format across **raw sources, structured intermediaries, and graph assertions** is critical. Picking the wrong format causes one of two fatal failure modes:

  

1. **The Distributed State Trap:** Trying to keep SQLite, Parquet, vector indexes, and RDF triple files in separate standalone stores leads to dirty writes, broken foreign keys, and synchronization bugs.
    
      
    
2. **The Serialization Tax:** Converting large corpora between incompatible JSON, RDF, and tabular representations introduces massive CPU overhead and memory thrashing.
    
      
    

The standard debates around storage formats fall into three operational layers:

  

```
[ LAYER 1: RAW INGESTION / ARTIFACTS ]
  ├── Unstructured: Content-Addressed Blob Store (CAS) on disk (PDF, MD, Audio)
  └── Tabular / Structured: Parquet / Arrow (or raw CSV/JSON preserved as blobs)
                            │
                            ▼
[ LAYER 2: INTERMEDIATE ENGINE (System of Record) ]
  └── Unified SQLite (WAL Mode):
        ├── Tables: assertions, evidence, entities, sources
        ├── FTS5: BM25 lexical search
        └── sqlite-vec: Vector similarity embeddings
                            │
                            ▼
[ LAYER 3: SEMANTIC PROJECTION (Query & Validation) ]
  ├── Ephemeral in-memory rdflib (Delta-SHACL gating)
  └── Exportable standard dumps (N-Quads / JSON-LD / Turtle)
```

### 1. The Debates: Format by Format

#### A. Structured / Tabular Intermediary: SQLite Tables vs. Parquet / Arrow

- **The Debate:** Should tabular inputs (CSVs, database exports) be converted into columnar Parquet files or inserted straight into SQLite relational tables?
    
      
    
- **Trade-offs:**
    
      
    - _Parquet / Arrow:_ Extremely fast for analytical scans across millions of rows, highly compressed, and memory-efficient. However, Parquet files are **immutable by design**; updating a single row requires rewriting the entire file or row-group, making it terrible for incremental ingestion, tracking retracted facts, or updating status flags.
        
          
        
    - _SQLite (B-Tree):_ Row-oriented, ACID-compliant, supports transactional updates, secondary indexes, and primary keys. In WAL (Write-Ahead Logging) mode, it handles mixed read/write workloads with near-zero latency.
        
          
        
- **The Verdict for Owler:**
    
      
    - Keep the raw CSV/Parquet file intact in the raw blob storage.
        
          
        
    - Ingest mapped tabular data directly into **SQLite tables**. SQLite acts as the transactional operational plane. Use Parquet only as an optional bulk export format for downstream analytics.
        
          
        

#### B. Graph Assertions: Relational Tables vs. Native RDF (Turtle / JSON-LD / HDT)

- **The Debate:** Should the knowledge graph live permanently on disk as an RDF format (like Turtle or N-Quads) or inside a relational schema?
    
      
    
- **Trade-offs:**
    
      
    - _JSON-LD:_ Great for web interchange, but slow to parse and notoriously complex when handling nested context and graph normalization.
        
          
        
    - _Turtle / N-Quads:_ Clean, semantic-web standard, but lacks indexed random-access queries unless ingested into a dedicated triple-store engine.
        
          
        
    - _Relational Reified Quad Table:_ Storing quads `(subject, predicate, object, graph_id)` alongside bitemporal and provenance columns in SQLite.
        
          
        
- **The Verdict for Owler:**
    
      
    - **Relational Quads in SQLite are the System of Record.** It gives you transactional updates, foreign keys linking assertions directly to evidence IDs, and indexed SQL queries out-of-the-box.
        
          
        
    - RDF standards (N-Quads or JSON-LD) are strictly treated as **export formats** generated on demand via `owler export --format=nquads`.
        
          
        

#### C. Unstructured Document Chunks: JSON-Lines vs. SQLite Blobs

- **The Debate:** When parsing markdown, PDFs, or audio transcripts into chunks with bounding boxes and line offsets, where do those chunks live?
    
      
    
- **Trade-offs:**
    
      
    - _JSONL Files on Disk:_ Easy to inspect with `jq` or text editors, but lacks transactional integrity. If an assertion references chunk #42 and someone deletes or re-chunks the file, the link breaks.
        
          
        
    - _SQLite `chunks` table:_ Foreign keys guarantee that an evidence locator cannot point to a deleted chunk. Can be combined with SQLite's built-in **FTS5** virtual table to give you instant full-text search (BM25) over source text without extra infrastructure.
        
          
        
- **The Verdict for Owler:**
    
      
    - Store parsed chunks directly inside SQLite in a `chunks` table, synchronized with an `FTS5` virtual table.
        
          
        

### 2. Consistency & Efficiency Patterns

To ensure high throughput and zero data corruption on an M4 Max (or any single-node local environment), adopt these three principles:

  

#### 1. Content-Addressed Storage (CAS) for Source Files

Never store mutable local file paths (e.g., `/Users/dev/data/report.pdf`) as primary identifiers, because paths change and files get edited in place.

  

- When a file is ingested, calculate its `sha256` hash.
    
      
    
- Store the original raw asset in a local content-addressed directory:
    
      
    
    ```
    .owler/sources/ab/cd/abcdef123456...bin
    ```
    
- Every assertion and evidence locator cites the `blob_sha256`. Even if git branches switch or files are renamed, evidence provenance remains mathematically verifiable.
    
      
    

#### 2. The Hybrid SQLite Blueprint (Data + Text + Vectors in One File)

Rather than running an external vector database (like Chroma or Qdrant) alongside SQLite, keep everything inside **one SQLite database file** using extensions:

  

|**Capability**|**Engine / Table**|**Purpose**|
|---|---|---|
|**Relational & Quads**|Standard B-Tree tables|Fast primary key lookups, bitemporal queries, foreign key integrity.|
|**Full-Text Search**|SQLite `FTS5` Extension|Sub-millisecond BM25 keyword matching for entity aliases and quotes.|
|**Vector Similarity**|`sqlite-vec` Virtual Table|Dense vector storage and exact/ANN similarity search for alignment.|

**Why this preserves consistency:** In a multi-store setup, adding an entity requires writing to SQLite, writing to the vector DB, and updating an inverted index. If the process crashes mid-way, you get orphaned vectors or missing records. In SQLite, all three writes execute inside **a single atomic transaction (`BEGIN TRANSACTION ... COMMIT`)**.

  

#### 3. Bitemporal Schema Design for Assertions

In a domain-agnostic engine, facts change, are contradicted, or get superseded. Never execute `DELETE` or `UPDATE` in-place on assertions:

  

SQL

```
CREATE TABLE assertion (
    id TEXT PRIMARY KEY,
    subject TEXT NOT NULL,
    predicate TEXT NOT NULL,
    object TEXT NOT NULL,
    kind TEXT CHECK(kind IN ('fact', 'observation', 'inference')),
    status TEXT CHECK(status IN ('accepted', 'quarantined', 'retracted')),
    
    -- Valid Time (When the event occurred in the real world)
    valid_from TEXT,
    valid_to TEXT,
    
    -- System / Transaction Time (When Owler recorded or retracted this assertion)
    recorded_at TEXT NOT NULL DEFAULT (datetime('now')),
    retracted_at TEXT,
    
    schema_ver TEXT NOT NULL,
    confidence REAL DEFAULT 1.0
);
```

- **Efficiency:** Adding a new state is an append-only operation.
    
      
    
- **Consistency:** You can recreate the exact semantic state of the knowledge graph at any point in the past by querying `WHERE recorded_at <= :timestamp AND (retracted_at IS NULL OR retracted_at > :timestamp)`.
    

### Storage Decision Matrix

|**Data Type**|**Winning Format**|**Why It Wins**|
|---|---|---|
|**Raw Assets (PDF, Audio, CSV)**|Content-Addressed Files (`sha256` path)|Zero file bloat in DB; immutable provenance.|
|**Extracted Text Chunks**|SQLite table + `FTS5` virtual table|Free text search, atomic transactional updates.|
|**Vector Embeddings**|`sqlite-vec` (`vec0` virtual table)|Colocated with metadata; zero-network vector queries.|
|**Semantic Graph (Quads)**|SQLite relational tables|Strict schema enforcement, bitemporal auditability, ACID safety.|
|**Interchange / Downstream**|Exportable JSON-LD / N-Quads|Standards compliance for external semantic web toolchains.|
