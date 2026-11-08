# Designing a next-generation ontology: frontier capabilities, System 1 models and architectural primitives

I think the most interesting opportunity is to stop thinking of an ontology as a taxonomy or a formal schema and start thinking of it as a living semantic system that can observe, interpret, reason about, validate and evolve its representation of reality.

That is a substantially different ambition.

A traditional ontology describes a domain. A next-generation ontology should also be able to:

- Discover new concepts from data.
    
- Understand the meaning of information across different modalities.
    
- Recognize when two sources describe the same entity.
    
- Represent uncertainty, contradictions and incomplete knowledge.
    
- Explain why a relationship exists.
    
- Detect when its conceptual model is no longer adequate.
    
- Learn from how people and AI agents use it.
    
- Expose its knowledge to other systems through machine-actionable interfaces.
    

I would call this direction an Adaptive, Evidence-Grounded Semantic System.

There are some interesting recent developments supporting this direction:

- A 2026 neuro-symbolic AI survey covering 178 papers identifies meta-cognition and self-assessment as substantially underexplored areas.
    
    sciencedirect.com
    
- A 2026 ontology-grounded GraphRAG architecture demonstrates the value of separating symbolic reasoning from neural language processing.
    
    link.springer.com
    
- An October 2026 EMNLP paper explores correcting ontology violations after knowledge extraction instead of repeatedly constraining the extraction process.
    
    aclanthology.org
    
- Research on the ontological continuum proposes that knowledge representations should be understood as occupying different positions between formal semantics and practical affordances.
    
    arxiv.org
    

Let's break down what I think the frontier features should be.

## 1. What differentiates a frontier ontology?

I would define eight capability levels.

## The evolution of ontology capabilities

1. Descriptive ontology
    
    Defines concepts, properties, hierarchies and relationships.
    
    Traditional
    
2. Integrative ontology
    
    Connects different schemas, databases, APIs and knowledge graphs.
    
3. Evidence-grounded ontology
    
    Links assertions to source documents, tables, images, timestamps and evidence.
    
4. Probabilistic ontology
    
    Represents uncertainty, competing interpretations and confidence.
    
5. Reasoning ontology
    
    Supports inference, constraints, temporal reasoning and causal relationships.
    
6. Adaptive ontology
    
    Detects new concepts, schema changes, emerging relationships and semantic drift.
    
7. Agent-native ontology
    
    Exposes concepts, constraints, operations and capabilities to autonomous AI agents.
    
8. Self-evaluating ontology
    
    Measures its own coverage, correctness, usefulness and limitations, and proposes improvements.
    
    Frontier
    

The distinction is important: a traditional ontology is primarily a model of a domain. The frontier version is also a model of its own knowledge, limitations and evolution.

## 2. The most interesting frontier features

Here are the capabilities I would consider particularly differentiating.
![[Pasted image 20261108113630.png]]
### Feature A: First-class evidence and provenance

[dvcs.w3.org](https://dvcs.w3.org/hg/prov/raw-file/default/primer/Primer.html?utm_source=chatgpt.com)

This is probably my number-one feature.

In traditional ontologies, you might represent:

text

```
Asset_123
  type: Transformer
  locatedIn: Building_A
  manufacturedBy: Company_X
```

But where did these facts come from?

A frontier ontology should represent each assertion as an object with its own metadata:

json

```
{
  "subject": "Asset_123",
  "predicate": "locatedIn",
  "object": "Building_A",
  "assertion_id": "A-987",
  "evidence": [
    {
      "source": "inspection_report.pdf",
      "page": 17,
      "span": "The transformer is installed in Building A."
    },
    {
      "source": "asset_database",
      "record_id": "123"
    }
  ],
  "confidence": 0.98,
  "valid_from": "2026-03-01",
  "status": "verified"
}
```

Notice the distinction between the entity and the assertion.

This allows you to:

- Retract a fact without deleting the entity.
    
- Update an assertion when new evidence appears.
    
- Track contradictory sources.
    
- Explain why a relationship exists.
    
- Distinguish machine-inferred facts from human-verified facts.
    

I would make evidence and provenance first-class architectural primitives, rather than optional metadata.

### Feature B: Temporal and contextual semantics

Most ontologies represent relationships as though they were timeless.

But reality changes.

For example:

- A company acquires another company.
    
- An employee changes departments.
    
- An asset changes location.
    
- A regulation becomes effective.
    
- A machine changes its operational status.
    

A more sophisticated ontology should support:

- Valid time: when something was true in the real world.
    
- Transaction time: when the system learned about it.
    
- Context: where, under which conditions and according to whom.
    
- Historical state: what was true at a particular point in time.
    

For example:

text

```
Asset_123
  locatedIn:
    Building_A
    valid: Jan-Mar 2026

  locatedIn:
    Building_B
    valid: Apr 2026 onwards
```

This is especially powerful when combined with provenance.

You can ask:

> Where was this asset located when the incident happened, according to the records available at that time?

That is much more sophisticated than a conventional graph query.

### Feature C: Uncertainty and conflicting knowledge

A conventional ontology generally represents formal axioms and facts, but does not naturally provide a complete model of uncertainty.

A frontier system should distinguish:

|Concept|Meaning|
|---|---|
|Confidence|How confident is the extraction or interpretation?|
|Evidence strength|How strong is the supporting evidence?|
|Source authority|How trustworthy is the source for this particular claim?|
|Agreement|How many independent sources support it?|
|Validity|Is the assertion currently valid?|
|Verification|Has a human or authoritative process confirmed it?|

For example:

text

```
PDF A: Equipment manufactured by Company X.
PDF B: Equipment manufactured by Company Y.
Database: Equipment manufactured by Company X.
```

The system should not simply overwrite one value with another.

Instead, it should preserve both claims, their evidence, their timestamps and their source identities.

It can then recommend a resolution.

This is an important distinction between a knowledge graph and an evidence-aware knowledge system.

### Feature D: Semantic self-discovery

[medium.com](https://medium.com/%40aiwithakashgoyal/beyond-simple-extraction-how-production-grade-ontologies-transform-graphrag-from-prototype-to-333742fa41a6?utm_source=chatgpt.com)

![[Pasted image 20261108113649.png]]
Imagine a system ingesting millions of documents.

Initially, the ontology contains:

text

```
Asset
 ├── Machine
 └── Vehicle
```

After analyzing new data, the system notices that a significant number of records describe a new recurring concept:

text

```
Asset
 ├── Machine
 ├── Vehicle
 └── AutonomousInspectionRobot
```

It should be capable of:

1. Detecting recurring patterns.
    
2. Proposing a new class or property.
    
3. Finding existing concepts that might already cover it.
    
4. Estimating the impact of introducing the concept.
    
5. Generating a candidate ontology modification.
    
6. Testing the change against existing data and competency questions.
    
7. Requesting approval when necessary.
    
8. Publishing a new version.
    

The important word is proposing.

The ontology should not silently change its semantics because an LLM observed a recurring pattern.

### Feature E: Semantic interoperability and translation

This is another major differentiator.

Imagine three ontologies:

text

```
Ontology A: Customer
Ontology B: Client
Ontology C: AccountHolder
```

The system should understand that they might refer to:

- Equivalent concepts.
    
- Different specializations of a common concept.
    
- Related but non-equivalent concepts.
    
- Context-dependent meanings.
    

It should be capable of generating and validating mappings between ontologies.

This is much more than string matching.

A good semantic translation engine should preserve:

- Meaning.
    
- Cardinality.
    
- Constraints.
    
- Units.
    
- Temporal semantics.
    
- Provenance.
    
- Uncertainty.
    

For example, translating `weight` from one ontology to another must consider whether it means gross weight, net weight or shipment weight.

### Feature F: Multimodal semantic grounding

[linkedin.com](https://www.linkedin.com/pulse/understanding-semantic-layers-bi-property-graphs-andreas-blumauer-5wpof?utm_source=chatgpt.com)

![[Pasted image 20261108113709.png]]
A frontier ontology should not be limited to concepts extracted from text.

It should be able to represent knowledge grounded in:

- Structured databases.
    
- Text and documents.
    
- Images.
    
- Video sequences.
    
- Audio.
    
- Sensor streams.
    
- Geospatial information.
    
- Events and processes.
    

The important primitive here is not simply `Document` or `Image`.

It is Observation.

For example:

text

```
Observation_001
  observedEntity: Asset_123
  observationType: VisualObservation
  modality: Image
  evidenceLocation: image_42.jpg
  region: bounding_box_01
  timestamp: 2026-03-10
  observedCondition: PossibleCorrosion
  confidence: 0.87
```

The ontology should distinguish an observation from an established fact.

This enables the system to reason across modalities without confusing machine perception with objective truth.

### Feature G: Agent-native capabilities
![[Pasted image 20261108113724.png]]

[metaphacts.com](https://metaphacts.com/solutions/products/metis?utm_source=chatgpt.com)

This is where I think the ontology architecture becomes particularly interesting.

An ontology traditionally defines what things are and how they relate.

But AI agents also need to know:

- What can be queried?
    
- What operations are permitted?
    
- What evidence is required?
    
- What constraints must be satisfied?
    
- Which actions can be performed?
    
- Which actions require human authorization?
    

For example:

text

```
Asset
  capabilities:
    - inspect
    - locate
    - retrieveMaintenanceHistory

  constraints:
    - inspectionRequiresAssetIdentifier
    - maintenanceRecordRequiresEvidence
```

This creates a semantic interface for agents.

The ontology becomes an explicit contract between agents, data systems and the domain.

### Feature H: Self-evaluation and semantic observability

A frontier ontology should know when it is failing.

Imagine a dashboard showing:

- 85% of source fields mapped to ontology concepts.
    
- 97% of relationships logically valid.
    
- 72% of competency questions answerable.
    
- 12% of extracted claims have unresolved conflicts.
    
- 8% of new entity types have no suitable ontology class.
    
- 15% of queries require concepts outside the current ontology.
    

The system should detect these problems and suggest improvements.

This is the difference between merely maintaining an ontology and managing an evolving semantic system.

## 3. How System 1 models could help

I interpret System 1 here in the Kahneman sense: fast, intuitive, pattern-recognition models, as opposed to slower, more deliberate System 2 reasoning.

This distinction is extremely useful for designing an ontology system.

The central idea:

System 1 discovers and proposes semantic interpretations. System 2 validates, reasons and decides what becomes accepted knowledge.

Neither should operate alone.

### System 1: semantic perception and intuition

These models are good candidates for:

- Recognizing concepts in documents.
    
- Identifying entities and relationships.
    
- Classifying data fields.
    
- Detecting potential duplicates.
    
- Identifying emerging terminology.
    
- Matching similar concepts.
    
- Detecting unusual patterns.
    
- Generating candidate ontology structures.
    
- Finding potentially relevant evidence.
    

Examples:

|Task|System 1 capability|
|---|---|
|Schema discovery|Recognize that `client_id` and `customer_ref` might represent the same concept|
|Document understanding|Identify that a paragraph describes a maintenance event|
|Entity resolution|Recognize that two differently named organizations might be identical|
|Ontology learning|Suggest a new class based on recurring patterns|
|Multimodal understanding|Connect an image to an asset mentioned in a report|
|Semantic matching|Suggest that two properties have similar meanings|
|Anomaly detection|Identify relationships that are unusual in the domain|

These tasks can often use smaller, cheaper models, embedding models or specialized multimodal models.

### System 2: semantic verification and reasoning

System 2 is responsible for the more demanding operations:

- Checking ontology consistency.
    
- Verifying domain and range restrictions.
    
- Checking cardinality.
    
- Resolving semantic ambiguity.
    
- Evaluating evidence.
    
- Testing competency questions.
    
- Validating ontology changes.
    
- Reasoning over complex relationships.
    
- Deciding whether a new concept should be accepted.
    

This layer can combine stronger reasoning models with deterministic symbolic tools.

### A practical architecture

## Dual-system semantic intelligence

SYSTEM 1 — PERCEPTION

Fast

Pattern recognition, extraction, similarity and hypothesis generation

- Small LLMs
    
- Embedding models
    
- Vision-language models
    
- OCR and speech models
    
- Classifiers and clustering
    
    Output: candidate concepts, mappings, entities, relationships and evidence
    

Candidate hypotheses and feedback

SYSTEM 2 — VERIFICATION

Deliberate

Formal validation, reasoning and controlled decisions

- Reasoning LLMs
    
- OWL reasoners
    
- SHACL validators
    
- SPARQL queries
    
- Rules and constraints
    
- Expert approval workflows
    
    Output: validated assertions, mappings and proposed ontology versions
    

SEMANTIC KNOWLEDGE SUBSTRATE

OntologyKnowledge graphEvidenceProvenanceVersions

Feedback from usage, validation failures and new source data returns to System 1.

### An important refinement: use a third component

I would actually introduce a third component: a System 0 — deterministic perception and normalization layer.

It performs operations that do not require LLM inference:

- Parsing schemas.
    
- Reading database metadata.
    
- Extracting foreign keys.
    
- Normalizing units.
    
- Parsing dates.
    
- Extracting document metadata.
    
- Detecting exact identifiers.
    
- Applying deterministic transformations.
    

Why?

Because using an LLM to infer something that can be established from a database constraint is unnecessary and potentially less reliable.

My preferred arrangement:

|System|Responsibility|Technology|
|---|---|---|
|System 0|Deterministic extraction|Parsers, SQL, ETL, rules|
|System 1|Probabilistic discovery|Small LLMs, embeddings, multimodal models|
|System 2|Deliberate verification|Reasoning LLMs, OWL, SHACL, expert review|

There is an important research direction here: the three systems should exchange structured hypotheses, evidence and validation results, rather than simply exchanging natural-language prompts.

The 2026 neuro-symbolic literature provides a good foundation for this separation. In particular, the research on loosely coupled symbolic and neural architectures illustrates how to maintain independent, inspectable reasoning substrates while using LLMs for language understanding.

sciencedirect.com

+1

## 4. What should be the core architectural primitives?

This is where I would spend the most design effort.

I would not start by defining classes such as Customer, Product, Organization or Asset.

I would first define the primitives that make it possible to represent any domain.

I propose ten foundational primitives.

## Ten semantic primitives

1. Entity

An identifiable thing in the domain.

Examples: Person, Organization, Machine, Product, Document.

Identity, canonical ID, aliases, type.

2. Concept

The meaning or category used to describe entities.

Examples: Customer, Asset, Contract, MaintenanceEvent.

Definition, hierarchy, equivalence, specialization.

3. Relation

A typed connection between entities or concepts.

Examples: owns, locatedIn, manufactures, dependsOn.

Domain, range, cardinality, semantics.

4. Assertion

A claim that something is true or was true.

Example: Asset_123 is located in Building_A.

Subject, predicate, object, status, confidence.

5. Evidence

The material supporting an assertion.

Examples: PDF passage, SQL row, image region, audio segment.

Source, locator, content hash, extraction details.

6. Observation

An interpretation or measurement derived from a source or the real world.

Examples: Detected corrosion, sensor reading, spoken statement.

Modality, observer, timestamp, measurement, confidence.

7. Context

The circumstances under which an assertion or observation applies.

Examples: Location, time, jurisdiction, organizational unit, scenario.

Temporal, spatial, situational and domain scope.

8. Constraint

A condition that must be satisfied.

Examples: An invoice must reference a supplier; a measurement must have a unit.

Logical axioms, validation rules, policies.

9. Process

An activity that transforms or creates something.

Examples: Inspection, approval, manufacturing, payment.

Inputs, outputs, participants, events, state transitions.

10. Capability

An operation that a human or AI agent can perform.

Examples: RetrieveMaintenanceHistory, VerifySupplier, InspectAsset.

Preconditions, permissions, inputs, outputs, side effects.

I would add three cross-cutting primitives that apply to all ten:

- Provenance: where a piece of knowledge came from.
    
- Version: which semantic model or state was applicable.
    
- Identity: how the system knows two references represent the same thing.
    

These are foundational, not decorative metadata.

### The most important distinction: Entity versus Assertion versus Evidence

Consider:

text

```
Entity:
  Transformer_123

Assertion:
  Transformer_123 locatedIn Building_A

Evidence:
  Inspection_Report.pdf, page 17

Observation:
  Visual inspection indicates corrosion

Context:
  Inspection conducted on 2026-03-10

Confidence:
  0.87
```

These should not be collapsed into one graph node or one property.

An entity can survive the deletion of an assertion. An assertion can be challenged without deleting its evidence. Evidence can support multiple assertions. An observation can remain uncertain indefinitely.

That separation gives you a much richer semantic architecture.

## 5. What should the ontology engineering process look like?

I would build an iterative process rather than a one-time ontology generation pipeline.

## Adaptive ontology engineering lifecycle

1. Observe
    
    Ingest databases, APIs, documents, images, audio, video and sensor data.
    
2. Discover
    
    Detect entities, schemas, concepts, relationships, events and terminology using System 0 and System 1.
    
3. Align
    
    Map discovered structures to existing ontology concepts and identify semantic equivalences or conflicts.
    
4. Propose
    
    Generate candidate concepts, relationships, axioms and ontology modifications.
    
5. Validate
    
    Use System 2, reasoners, SHACL, competency questions and expert review.
    
6. Commit
    
    Publish a versioned ontology change, preserving mappings, provenance and backward compatibility.
    
7. Populate
    
    Connect real-world entities, assertions, observations and evidence to the ontology.
    
8. Reason and serve
    
    Expose semantic queries, knowledge retrieval and agent capabilities.
    
9. Evaluate
    
    Measure quality, usage, coverage, errors and downstream performance.
    
10. Evolve
    
    Use new data, validation failures and human feedback to improve the model.
    

Continuous cycle: new evidence and usage patterns initiate another iteration.

### An important architectural rule: separate discovery from commitment

I would implement a semantic change-management mechanism.

For example, System 1 discovers that a new type of entity appears in 300 documents.

It proposes:

text

```
New concept:
  AutonomousInspectionRobot

Parent:
  InspectionEquipment

Evidence:
  300 document references
  24 structured records

Confidence:
  0.91
```

System 2 then evaluates:

- Does this concept already exist?
    
- Is it semantically distinct?
    
- Is the proposed parent correct?
    
- Does it introduce logical inconsistencies?
    
- Does it improve competency-question coverage?
    
- Does it break existing mappings?
    
- Does it create unnecessary complexity?
    

The result might be:

text

```
PROPOSAL
   |
   +-- ACCEPT
   |
   +-- REJECT
   |
   +-- MERGE WITH EXISTING CONCEPT
   |
   +-- REQUEST EXPERT REVIEW
```

This is effectively semantic version control.

I would also preserve the ability to roll back changes and reproduce the graph state under any previous ontology version.

## 6. The architecture I would actually build

Here is my proposed architecture for a frontier implementation.

[ai-hive.net](https://www.ai-hive.net/neuralsymbolicai?utm_source=chatgpt.com)

I would organize it into six subsystems.

|Subsystem|Main responsibility|Key components|
|---|---|---|
|1. Perception|Understand incoming data|Parsers, OCR, VLMs, embeddings, LLMs|
|2. Semantic discovery|Discover concepts and mappings|Schema matching, entity resolution, ontology induction|
|3. Knowledge representation|Maintain semantic structures|Ontology, graph, assertions, evidence, temporal model|
|4. Reasoning and validation|Ensure correctness|OWL, SHACL, SPARQL, rules, reasoning LLMs|
|5. Intelligence and evolution|Improve the ontology|Gap detection, drift detection, change proposals, evaluation|
|6. Agent interface|Enable applications and AI agents|APIs, semantic search, query planning, capabilities, policies|

### Suggested technology choices

These are implementation candidates, not mandatory components.

|Concern|Technologies|
|---|---|
|Ontology representation|OWL 2, RDF, RDFS, SKOS|
|Constraints|SHACL|
|Query|SPARQL|
|Reasoning|HermiT, ELK|
|Ontology editing|Protégé|
|Graph infrastructure|GraphDB, Stardog, Neo4j|
|Vector retrieval|Qdrant, Milvus, pgvector|
|Document parsing|Docling, Unstructured|
|Semantic extraction|LLMs, OntoGPT|
|Entity resolution|Embeddings, record linkage, LLMs|
|Orchestration|Agent workflows, queues, event-driven services|
|Provenance|W3C PROV-O|
|Temporal semantics|OWL-Time, temporal graph patterns|

One particularly important design decision: I would not force every assertion, document chunk and embedding into the same graph database.

The semantic layer should be logically unified, while its physical storage can be distributed.

For example:

- RDF store for formal semantics.
    
- Graph database for traversal.
    
- Object storage for original multimedia.
    
- Vector database for semantic retrieval.
    
- Relational database for operational metadata.
    
- Provenance service for assertion lineage.
    

## 7. What would make this genuinely differentiated?

If I were evaluating competing ontology platforms, I would look beyond the number of supported formats or classes.

I would assess these ten frontier capabilities:

|Capability|Differentiating question|
|---|---|
|Semantic discovery|Can it discover new concepts without manual modeling?|
|Cross-modal grounding|Can it connect text, images, audio and structured records?|
|Evidence-native|Can every assertion be traced to evidence?|
|Uncertainty-aware|Can it preserve contradictory interpretations?|
|Temporal reasoning|Can it reconstruct what was true at any point in time?|
|Semantic alignment|Can it map different domain ontologies without losing meaning?|
|Self-evaluation|Can it identify its own semantic gaps?|
|Controlled evolution|Can it evolve without silently breaking existing applications?|
|Agent-native|Can AI agents discover and use its semantic capabilities?|
|Explainability|Can it explain why a fact, mapping or inference exists?|

I would particularly emphasize the combination of four features:

## The four pillars of a frontier ontology

Perception

Discover semantics from heterogeneous reality.

Reasoning

Validate and infer knowledge.

Evolution

Improve the semantic model continuously.

Trust

Preserve evidence, provenance and control.

## 8. An interesting research opportunity: the ontology as a meta-model

There is one further idea I would investigate.

Instead of just having an ontology that describes a domain, create a higher-level semantic model that describes:

1. The domain ontology.
    
2. How that ontology was constructed.
    
3. What evidence supports its concepts.
    
4. What constraints govern its evolution.
    
5. How it is evaluated.
    
6. What agents can do with it.
    

In other words, the system also has an ontology about its own ontology.

For example:

text

```
Ontology
  ├── contains → Concept
  ├── contains → Relation
  ├── governedBy → Constraint
  ├── derivedFrom → Source
  ├── evaluatedBy → Metric
  ├── versionedAs → OntologyVersion
  └── maintainedBy → Agent

OntologyChange
  ├── proposes → Concept
  ├── supportedBy → Evidence
  ├── validatedBy → ValidationResult
  ├── approvedBy → HumanOrAgent
  └── produces → OntologyVersion
```

This makes ontology engineering itself observable, explainable and automatable.

It also opens the possibility of semantic agents that can diagnose and repair deficiencies in their own knowledge structures.

This is closely related to the emerging idea of meta-cognition in neuro-symbolic AI, which remains comparatively underexplored.

sciencedirect.com

+1

## 9. My proposed research agenda

If I were turning this into a serious research project or a new technology platform, I would formulate five research themes:

|Research theme|Central question|
|---|---|
|Adaptive ontology induction|How can an ontology discover and propose new concepts from heterogeneous data?|
|Evidence-centric semantics|How can evidence, uncertainty and provenance become first-class semantic objects?|
|Dual-system ontology intelligence|How should fast neural discovery and deliberate symbolic verification cooperate?|
|Autonomous ontology evolution|How can an ontology evolve without semantic regression?|
|Semantic self-evaluation|How can an ontology identify and measure its own knowledge gaps?|

The most interesting combination, in my opinion, is the third and fourth themes.

### A concrete experiment

Build a prototype with three data sources:

- A relational database with 50 tables.
    
- 10,000 technical documents.
    
- 5,000 images associated with those documents.
    

Then compare three approaches:

|Approach|Architecture|
|---|---|
|Baseline|Manually designed ontology + conventional extraction|
|Approach A|LLM-generated ontology + knowledge graph|
|Approach B|Dual-system adaptive ontology + evidence-grounded graph|

Measure:

- Concept discovery precision and recall.
    
- Schema mapping F1.
    
- Entity resolution F1.
    
- Cross-modal grounding accuracy.
    
- Logical consistency.
    
- Evidence traceability.
    
- Competency question coverage.
    
- Ontology change regression.
    
- Human effort required per accepted change.
    

The most important experiment would be whether Approach B can discover genuinely useful new concepts while maintaining semantic correctness and traceability.

That would be a meaningful contribution beyond simply showing that LLMs can generate ontologies.

## 10. The direction I would bet on

My mental model is:

An ontology should evolve from a static description of reality into a continuously learning, evidence-grounded semantic operating system.

It would have:

- System 0 to extract deterministic structure.
    
- System 1 to perceive and discover semantics.
    
- System 2 to reason and validate.
    
- A formal semantic substrate to preserve meaning.
    
- An evidence substrate to preserve trust.
    
- An evolution engine to improve the ontology.
    
- An agent interface to make the knowledge actionable.
    

The differentiator isn't that it uses an LLM. It is that it can learn new semantics from the world without losing control over what it knows, why it knows it and how that knowledge changes.

One particularly promising product/research concept would be an Ontology Intelligence Engine: a platform that ingests heterogeneous enterprise data, builds an ontology, continuously identifies semantic gaps, proposes improvements, validates them and exposes the resulting knowledge to AI agents.

That is a considerably more ambitious concept than an ontology editor or an LLM-based ontology generator.