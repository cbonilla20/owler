
Pairing this engine with an interactive coding agent like Claude Code shifts the entire design. In a pure platform approach, you would have to write complex, brittle heuristic code inside the engine to guess schemas, parse unknown formats, and infer business logic.

  

With Claude Code in the loop, **the agent acts as the schema designer, ETL engineer, and test author**, while the engine serves as the **deterministic execution runtime, verification gate, and immutable store of record**.

  

```
  ┌────────────────────────────────────────────────────────────────────────┐
  │                   HUMAN OPERATOR (Strategic Intent)                    │
  │     "Turn this dump of clinical trial PDFs and CSVs into an ontology"   │
  └───────────────────────────────────┬────────────────────────────────────┘
                                      │
                                      ▼
  ┌────────────────────────────────────────────────────────────────────────┐
  │                 CODING AGENT (e.g., Claude Code / CLI)                 │
  │  • Profiles raw data & inspects samples                                │
  │  • Authors domain schema (`schema.yaml`) & SHACL shapes (`shapes.ttl`) │
  │  • Writes deterministic S0 parsers (`mappings.py`)                     │
  │  • Authors Competency Questions as test suites (`cqs.py`)              │
  └───────────────────┬───────────────────────────────▲────────────────────┘
                      │ Emits config & code           │ Feeds anomalies & proposals
                      ▼                               │
  ┌───────────────────────────────────────────────────┴────────────────────┐
  │                     THE ENGINE RUNTIME (Owler)                         │
  │  • Ingests bulk data via S0 parsers & local SLM fallback (S1)          │
  │  • Enforces constraints via Delta-SHACL (S2)                           │
  │  • Stores immutable assertions + source locators (SQLite + vec)        │
  │  • Exposes dynamic MCP tools & SPARQL endpoints to querying agents     │
  └────────────────────────────────────────────────────────────────────────┘
```

### 1. Division of Labor: Engine vs. Coding Agent

|**Task**|**Handled by Coding Agent (Claude Code)**|**Handled by Engine Runtime (Owler)**|
|---|---|---|
|**Data Profiling**|Samples headers, inspects directory structures, reads raw PDF/text fragments.|Provides CLI inspection commands (`owler profile <dir>`).|
|**Schema Creation**|Hypothesizes the initial seed schema, classes, and properties; writes `schema.yaml`.|Validates that `schema.yaml` conforms to meta-ontological rules (e.g., valid URIs, no circular parentage).|
|**S0 Parser Authoring**|Generates Python parsing scripts or regex extractors for domain-specific tables and filenames.|Executes parsers deterministically in a sandbox; records blob hashes and row/byte locators.|
|**Constraint Definition**|Translates business requirements into formal validation rules (`shapes.ttl`).|Runs fast Delta-SHACL validation over incoming candidate assertions in-memory.|
|**Schema Drift & Review**|Reads quarantined triples and schema proposals, prompts the user, and updates the schema.|Accumulates unmapped semantic clusters into a persistent proposal queue.|
|**Verification & CQs**|Writes pytest-style Competency Questions in Python or SPARQL.|Executes CQs against the graph and reports coverage regressions.|

### 2. The Collaborative Lifecycle

#### Step 1: Profiling & Seed Bootstrapping

The human points the coding agent at a data directory.

  

- **Agent action:** Calls `owler inspect ./data --sample 5`.
    
      
    
- **Agent output:** The agent inspects column distributions, document headers, and metadata, then synthesizes a `domain/schema.yaml`:
    
      
    
    YAML
    
    ```
    version: "1.0.0"
    namespace: "urn:domain:clinical:"
    classes:
      Trial:
        description: "A clinical study protocol"
        parent: "owl:Thing"
      Investigator:
        description: "Principal investigator conducting the trial"
      AdverseEvent:
        description: "Reported adverse reaction during trial"
    relations:
      led_by:
        domain: Trial
        range: Investigator
      reported_event:
        domain: Trial
        range: AdverseEvent
    ```
    

#### Step 2: Agent-Generated S0 Deterministic Mappers

Rather than relying on an LLM to extract every single row of a 100,000-row CSV during runtime, Claude Code writes a bespoke `domain/mappers.py`:

  

- The script maps tabular columns directly to the classes and predicates defined in `schema.yaml`.
    
      
    
- The agent writes regexes for domain-specific identifiers (e.g., `NCT\d{8}` for clinical trial IDs).
    
      
    
- The engine runs these mappings at native Python/Rust speed ($0.00 cost, zero hallucinations).
    
      
    

#### Step 3: Agent-Authored Competency Questions (CQs)

Before running the bulk ingestion, the coding agent writes a test fixture of Competency Questions in `domain/tests/test_cqs.py`:

  

- _CQ 1:_ "Which trials conducted by Dr. Smith reported Phase 3 cardiac adverse events?"
    
      
    
- _Implementation:_ A SPARQL query template with expected gold assertions. This establishes an automated regression harness from minute zero.
    
      
    

#### Step 4: Batch Ingestion & Dynamic S1 Fallback

The engine ingests the data:

  

- Tabular rows bypass LLMs completely via `domain/mappers.py`.
    
      
    
- Unstructured narrative documents (case notes, protocols) are processed by the local SLM (e.g., Qwen-2.5-7B), constrained strictly by `schema.yaml`.
    
      
    
- All candidate assertions pass through the engine's Delta-SHACL gate.
    
      
    

#### Step 5: Interactive Triage of Quarantined Proposals

When the local SLM encounters novel concepts (e.g., _"DosageAdjustment"_ wasn't in the initial schema):

  

- The engine places them in `proposals.jsonl`.
    
      
    
- Claude Code runs `owler review` and reports:
    
      
    
    > _"Found 42 instances of unmapped predicate 'adjusted_dosage_for'. Recommend adding `DosageAdjustment` class and property `adjusted_dosage_for(Trial, DosageAdjustment)` to `schema.yaml`. Approve? [Y/n]"_
    > 
    >   
    
- Upon confirmation, the agent updates `schema.yaml` and re-runs `pytest domain/tests/test_cqs.py` to ensure no prior queries broke.
    
      
    

### 3. File-First Architecture: Making It Agent-Native

Coding agents work best when the project state is stored as **plain text, version-controlled files in a repository** rather than hidden in proprietary binary databases or GUI configurations.

  

```
my-project/
├── .owler/
│   ├── store.sqlite          # System of record: assertions, evidence, embeddings
│   └── cache/                # Cached AST tokens, PDF layout OCR caches
├── domain/
│   ├── schema.yaml           # Classes, relations, namespaces
│   ├── shapes.ttl            # Auto-generated & hand-refined SHACL shapes
│   ├── mappers.py            # Agent-written Python parsers for deterministic S0
│   └── cqs/                  # Competency questions (SPARQL + expected outputs)
│       ├── cq01_trials.rq
│       └── cq01_trials.json
└── data/                     # Raw CSVs, PDFs, Markdown docs, audio
```

### 4. Critical Questions to Resolve Before Building

1. **Execution Model for Agent-Generated Code:**
    
      
    - Since Claude Code will write custom `mappers.py` files to parse tabular and semi-structured sources, should Owler run them directly in the host Python environment via dynamic imports, or execute them inside an isolated process/worker to avoid crashing the core daemon?
        
          
        
2. **Schema-to-Shape Synchronization:**
    
      
    - When Claude Code edits `schema.yaml`, should the engine automatically compile it into `shapes.ttl` (generating baseline cardinality and range checks), allowing the agent to append custom SHACL rules manually?
        
          
        
3. **Query Interface for Downstream Agents:**
    
      
    - Once the graph is built, how should downstream consumer agents query it? Does Owler auto-generate an MCP configuration file (`mcp.json`) exposing dynamic tools tailored to the classes in `schema.yaml` (e.g., `lookup_trial_by_id`, `find_adverse_events`) alongside raw SPARQL?
        
          
        

How do you envision the division of code: should the agent write pure Python extractors directly into `domain/mappers.py`, or should the engine use a declarative format (like YAML or JSON mappings) that the agent generates?