The frontier of ontology design is shifting from "static schema" to "dynamic semantic control plane"—ontologies are no longer just describing the world, but are becoming executable contracts, agent memory, and components of reasoning architectures. To differentiate frontier features, the most direct dimension is to look at whether an ontology possesses **dual-system reasoning capability**: can it both rapidly and approximately categorize (System 1), and perform rigorous logical verification (System 2).

### Frontier Features: What Distinguishes "Good Enough" from "Frontier"

**Frontier Feature One: Coupling Typicality Reasoning with Classical Logic (Dual-System Architecture)**
Traditional ontologies rely solely on Description Logic (DL), which can precisely define "water is H₂O," but cannot handle "water is usually liquid, colorless, and odorless" such typicality knowledge. Frontier approaches introduce a dual-process architecture: **System 1 (S1)** uses Conceptual Spaces to represent prototypical features of concepts, performing rapid similarity computation and approximate categorization through vector distances; **System 2 (S2)** uses DL ontologies for rigorous inference and consistency checking. S1 executes first to produce candidate categories, which are then refined by S2 . This means ontologies can tolerate "fuzziness" while preserving logical rigor—a critical capability for handling real-world unstructured data.

**Frontier Feature Two: From Passive Schema to Agent Memory and Executable Contracts**
Ontologies are becoming the memory layer for LLM agents. LLMs are inherently stateless; RAG only performs similarity retrieval over static documents, insufficient for long-lived agents. Frontier practice is to use ontologies to organize **semantic memory** (stable concepts, relations, facts) and **episodic memory** (events, observations, decisions), with temporal markers and provenance . More激进ly, ontologies are being "compiled" into callable tool contracts: through protocols like MCP (Model Context Protocol), ontology constraints are embedded into tool schemas that agents call, and generation results must satisfy SHACL validation . The ontology moves from "describing the world" to "constraining actions."

**Frontier Feature Three: Co-evolution and Semantic Control Plane**
Traditional ontologies are static; frontier ontologies co-evolve with knowledge graphs. In large-scale knowledge graphs, ontologies shift from fixed schemas to **dynamic semantic control planes**, driving SHACL streaming validation, federated querying, and neuro-symbolic embedding integration . RDF 1.2's quoted triples and LinkML's cross-compilation capability (to OWL/SHACL, etc.) are providing infrastructure support for this . Simultaneously, production deployments exhibit a clear divide: most GraphRAG implementations use **inductively generated graphs** (LLM extraction from text), not pre-existing formal ontologies; only a few production systems like AstraZeneca BIKG and Airbus Skywise adopt formal ontologies as substrate . This reveals a key tension on the frontier: the trade-off between ontology rigor and construction cost.

### How System 1 Models Help

The core value of System 1 is **rapid typicality categorization**, compensating for DL ontologies' deficiencies in handling exceptions and fuzzy boundaries. Concrete mechanisms are as follows:

- **Conceptual Spaces**: Concepts correspond to convex regions in multidimensional quality space, with prototypes at the geometric centers of regions. Instances are represented as points, and similarity is computed via weighted Euclidean distance (within domains) plus Manhattan distance (across domains) . This naturally supports soft boundaries and typicality gradients.
- **S1→S2 Information Flow**: S1 first performs rapid categorization and provides candidate results to S2; S2 then uses DL reasoning to verify and refine. For example, input "the animal that eats bananas," S1 rapidly matches "monkey" based on prototypical features, and S2 verifies its taxonomic position .
- **Architectural Significance for Ontologies**: S1 enables ontologies to handle "prototype effects" that cannot be expressed in DL—such as "penguins are birds, but they are atypical birds." This is particularly valuable for connecting unstructured data (text, multimedia) because content extracted from these sources often carries typicality and exceptions, rather than strict logical definitions.

### Core Primitives of Architecture and Processes

Based on dual-system architecture and frontier practices, core primitives can be organized into three layers:

**Representation Primitives**
- **Class / Concept**: Both DL class definitions (necessary/sufficient conditions) and Conceptual Spaces regions (with prototypes and soft boundaries) .
- **Property / Relation**: Domain and range constraints in OWL, as well as SHACL property shapes for validation .
- **Instance**: Points in Conceptual Spaces, or individuals in RDF .
- **Provenance**: PROV-O style traceability, recording source (quote, page, section) for each fact—critical for LLM-generated ontologies .
- **Temporal Marker**: Distinguishing current from outdated knowledge, supporting episodic memory .

**Process Primitives**
- **S1 Rapid Categorization**: Similarity computation based on Conceptual Spaces, producing candidate categories .
- **S2 Logical Verification**: DL reasoning, consistency checking, classification .
- **Induction and Alignment**: LLM extracts candidate classes/properties from text, aligns to baseline ontology (reuse/extension/new), preserves rationale .
- **Validation and Constraint Checking**: SHACL shapes enforce data validity .
- **Query and Traversal**: SPARQL, MCP tool calls, agent graph navigation .

**Interaction Primitives**
- **MCP Tool Interface**: Exposing ontology query and composition operations as tools callable by agents .
- **Schema Card**: Merging selected baseline ontologies into a composable schema with source tracing .
- **Action Graph**: Bridging nouns in the semantic graph with verbs/capabilities, defining what agents can do .

**A Key Engineering Judgment**: If your goal is to connect structured and unstructured data while maintaining logical rigor, pure DL ontologies are insufficient—you need dual-system architecture. If your goal is to let agents autonomously operate on knowledge, ontology compilation into MCP tools plus SHACL validation is the current frontier practice. If your goal is large-scale knowledge graph construction, induction first, then alignment to baseline ontologies, is the mainstream production path—but be aware that most production GraphRAG does not use formal ontologies as substrate .

If you'd like, I can further expand on the engineering implementation details of any of these primitives, or compare the trade-offs between induction-first and ontology-first approaches in specific domains.