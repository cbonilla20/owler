
# Ontologies in the AI era: research landscape, repositories, multimodal integration and evaluation

The most important shift in ontology research during 2025–2026 is that ontologies are moving from being primarily static semantic models toward becoming semantic integration layers for heterogeneous data and AI systems.

The interesting convergence is between:

- Traditional ontology engineering (OWL, RDF, RDFS, SKOS).
    
- Knowledge graphs and graph-based data integration.
    
- LLM-based ontology construction and maintenance.
    
- Retrieval-augmented generation (RAG) and GraphRAG.
    
- Multimodal AI: documents, tables, images, audio, video and spatial data.
    
- Automated entity resolution, schema matching and semantic alignment.
    

I'll use the last 12 months relative to November 8, 2026: November 8, 2025 – November 8, 2026.

One important distinction: not every paper about knowledge graphs is an ontology paper. I'll prioritize work where ontologies play a meaningful role in schema definition, semantic alignment, knowledge extraction, or validation.

## 1. Ten significant papers to read

This is a curated reading list, not a citation-count ranking. I prioritize methodological contributions, relevance to heterogeneous data integration, evaluation quality and availability of implementations.

|#|Paper|Year|Why it matters|
|---|---|---|---|
|1|[BURR: A Benchmark for Ontology Learning from Relational Databases](https://doi.org/10.1145/3769770?utm_source=chatgpt.com)|2025|Benchmarking the transformation of relational databases into ontologies.|
|2|[Ontology-Guided Knowledge Graph Construction from Structured Metadata and Climate Science Publications](https://aclanthology.org/2026.aacl-long.252/?utm_source=chatgpt.com)|2026|Excellent example of combining structured metadata, controlled vocabularies and scientific documents.|
|3|[Extended NeOn-GPT: Advancing LLM-Powered Ontology Learning Through Ontology Reuse and Automated Verification](https://journals.sagepub.com/doi/10.1177/22104968261453138?utm_source=chatgpt.com)|2026|End-to-end ontology engineering with reuse, validation and repair.|
|4|[Ontology-Aware Prompting for Knowledge Graph Construction from Text](https://journals.sagepub.com/doi/10.3233/SSW260009?utm_source=chatgpt.com)|2026|Uses ontology-aware constraints to improve extraction of RDF knowledge from unstructured text.|
|5|[MOIE-KG: A Multi-Agent Framework for Ontology-Guided Open Information Extraction and Knowledge Graph Construction](https://www.sciencedirect.com/science/article/pii/S0950705126018356?utm_source=chatgpt.com)|2026|Treats the ontology as a dynamic semantic intermediate representation for long documents.|
|6|[Large Language Models for Scholarly Ontology Generation: An Extensive Analysis in the Engineering Field](https://www.sciencedirect.com/science/article/pii/S0306457325002031?utm_source=chatgpt.com)|2026|Compares 17 LLMs for domain ontology generation and introduces a specialized dataset.|
|7|[Ontology Matching 2025: Workshop Proceedings](https://ceur-ws.org/Vol-4144/?utm_source=chatgpt.com)|2025|Important collection covering LLM-based ontology matching, retrieval and tabular entity linking.|
|8|[Retrieval-Augmented Generation of Ontologies from Relational Databases](https://link.springer.com/book/10.1007/978-3-032-42015-2?utm_source=chatgpt.com)|2026|Particularly interesting for schema discovery and generating ontology structures from existing databases.|
|9|[OPICE: Ontology-Guided Pseudo-Label Generation and Inter-Modal Consistency Enhancement](https://doi.org/10.3390/electronics15020254?utm_source=chatgpt.com)|2026|Combines ontology guidance with textual, visual and structural representations.|
|10|[OntologyBench: Can Dense Retrieval Satisfy Structured Biomedical Constraints?](https://aclanthology.org/2026.emnlp-main.595/?utm_source=chatgpt.com)|2026|Tests whether vector retrieval can actually respect semantic and relational constraints encoded in ontologies.|

A few particularly important observations from these papers:

### A. BURR: bridging relational databases and ontologies

This is one of the most relevant contributions if your starting point is enterprise data.

The problem is that a relational database does not directly express all the semantics of an ontology.

For example:

text

```
CUSTOMER
  customer_id
  name
  country_id

ORDER
  order_id
  customer_id
  order_date

COUNTRY
  country_id
  country_name
```

A database-to-ontology transformation needs to infer:

text

```
Customer
  ├── hasName
  ├── locatedIn → Country
  └── places → Order

Order
  └── orderedBy → Customer
```

The paper introduces 54 benchmark scenarios, including real-world mappings, and a mapping-based evaluation metric.

One especially interesting finding: simple rule-based systems currently outperform some LLM-based ontology-learning approaches. This is a useful reminder that LLMs are not automatically better at schema discovery.

doi.org

+1

### B. ClimateKG: connecting structured metadata with documents

Especially relevant to multimodal integration architectures

The ClimateKG work is an excellent architectural example.

It starts with structured knowledge sources:

- ESGF dataset metadata.
    
- CMIP6 controlled vocabularies.
    
- GCMD keywords.
    
- GeoNames.
    

Then it processes scientific publications using LLM agents.

The process is approximately:

1. Extract entities, facts and relationships from papers.
    
2. Preserve the original textual evidence for each extracted fact.
    
3. Map entities to canonical entities in the existing knowledge graph.
    
4. Validate relationships against the ontology.
    
5. Reject facts that fail validation.
    
6. Add accepted knowledge to the graph.
    

The resulting graph contains 133,990 nodes and 755,308 relations. The authors report that 98.96% of 23,327 retained publication-derived triples were judged correct.

This is a particularly valuable pattern because the ontology is not merely used to classify extracted text. It acts as a semantic contract between the original structured sources and the extracted information.

aclanthology.org

+1

### C. Extended NeOn-GPT: ontology engineering as a lifecycle

This work is important because it goes beyond extracting triples.

It covers:

- Requirements specification.
    
- Competency question generation.
    
- Conceptualization.
    
- Formal ontology construction.
    
- Population.
    
- Documentation.
    
- Automated verification and repair.
    

The architecture combines LLM generation with external verification tools. This is a much more sustainable approach than asking an LLM to generate an entire OWL ontology in one prompt.

journals.sagepub.com

### D. Ontology-aware extraction from text

This paper demonstrates another useful approach: rather than extracting arbitrary triples and trying to clean them up later, ontology information is incorporated into the extraction prompts.

Its reported experiments on Text2KGBench show improvements of up to 2.3 times over LLM baselines, with ontology conformance above 0.90 in most evaluated DBpedia-WebNLG domains.

journals.sagepub.com

### E. The multimodal direction

OPICE and related multimodal entity alignment research are worth following.

The key idea is that a real-world entity can have several representations:

- A structured record.
    
- A textual description.
    
- An image.
    
- A set of graph relationships.
    
- Potentially audio or video evidence.
    

The system learns to align those representations into a common semantic representation.

OPICE reports an average 6.8% improvement in Hit@1 over its strongest self-supervised baseline on its reported datasets.

mdpi.com

+1

One caveat: these multimodal entity-alignment approaches are not necessarily general-purpose ontology-learning systems. They solve a related but narrower problem.

## 2. Ten repositories and research projects worth exploring

Here I distinguish between repositories released in the research window and established projects that remain valuable implementation foundations. I would not interpret all ten as newly created during the last year.

|#|Repository / project|Main purpose|Relevance|
|---|---|---|---|
|1|[ClimateKG](https://github.com/aayushacharya/climatekg?utm_source=chatgpt.com)|Structured metadata + scientific publications → ontology-grounded KG|Very high|
|2|[Ontology-Aware KG Construction](https://github.com/dice-group/ontology-aware-kg-construction?utm_source=chatgpt.com)|Ontology-constrained extraction from text|Very high|
|3|[CQ4OE](https://oeg-upm.github.io/cq4oe-benchmark/?utm_source=chatgpt.com)|Competency-question-based ontology evaluation|Very high|
|4|[LLMs4OL](https://github.com/HamedBabaei/LLMs4OL?utm_source=chatgpt.com)|LLM ontology-learning challenge and implementations|Very high|
|5|[NeOn-GPT](https://github.com/andreamust/NEON-GPT?utm_source=chatgpt.com)|LLM-assisted ontology engineering|Very high|
|6|[OntoGPT](https://github.com/monarch-initiative/ontogpt?utm_source=chatgpt.com)|Extract structured knowledge from text using ontology-driven templates|Very high|
|7|[LLM4OE-SLR](https://github.com/oeg-upm/llm4oe-slr?utm_source=chatgpt.com)|Literature corpus and analysis of LLMs for ontology engineering|High|
|8|[ADMS](https://github.com/SEMICeu/ADMS?utm_source=chatgpt.com)|Asset description metadata and semantic interoperability|Medium|
|9|[RDFLib](https://github.com/RDFLib/rdflib?utm_source=chatgpt.com)|RDF graph processing and serialization|High|
|10|[SHACL](https://github.com/TopQuadrant/shacl?utm_source=chatgpt.com)|Graph validation and semantic constraints|High|

A few qualifications about this list:

- CQ4OE is a 2026 evaluation benchmark, not an ontology-generation engine. Its value is in evaluating generated ontologies against competency questions.
    
    oeg-upm.github.io
    
- LLMs4OL is particularly useful for finding current implementations and comparing competing approaches. Its 2026 challenge includes retrieval-augmented ontology extraction, vocabulary-constrained filtering and ensemble methods.
    
    Accepted Papers
    
- OntoGPT and NeOn-GPT are established projects rather than necessarily new 2026 releases.
    
- RDFLib and SHACL are infrastructure foundations, not recent research contributions.
    

My recommendation: start with ClimateKG, BURR, CQ4OE, Ontology-Aware KG Construction and Extended NeOn-GPT. Together they cover the main stages of a modern semantic integration architecture.

## 3. How are ontologies connecting structured and unstructured data?

This is probably the most interesting part of the research.

I see five main architectural patterns emerging.
![[Pasted image 20261108111855.png]]
### Pattern 1: Ontology as a semantic integration layer

[vuonogroup.com](https://www.vuonogroup.com/blog/semantic-layer-is-infrastucture-enterprise-ai-requires?utm_source=chatgpt.com)

Imagine an organization with:

- PostgreSQL databases.
    
- Excel files.
    
- ERP and CRM systems.
    
- PDF reports.
    
- Technical documentation.
    
- Images and videos.
    
- Emails and meeting transcripts.
    

The ontology defines a common semantic vocabulary across these systems.

For example, consider an organization managing infrastructure assets.

The database contains:

text

```
asset_id = 123
asset_type = transformer
location_id = 45
manufacturer_id = 9
```

A PDF report says:

text

```
The transformer installed at the northern substation
experienced overheating during the inspection in March.
```

An image contains a photograph of the equipment.

The ontology provides the common conceptual structure:

text

```
Asset
 ├── AssetType
 ├── Manufacturer
 ├── Location
 ├── Inspection
 │    ├── InspectionDate
 │    └── Finding
 └── hasEvidence
      ├── Document
      ├── Image
      └── Video
```

All three sources can now refer to the same asset.

The important thing is that the ontology does not necessarily store the original document, image or database record. It establishes the semantics and relationships between them.

This is a crucial architectural distinction.

### Pattern 2: Ontology-guided information extraction

[huggingface.co](https://huggingface.co/papers/2512.00590?utm_source=chatgpt.com)

This is one of the most active research directions.
![[Pasted image 20261108111919.png]]
The pipeline looks like this:

text

```
             PDF / DOC / HTML
                     |
                     v
              Document parsing
                     |
                     v
            Entity identification
                     |
                     v
           Relationship extraction
                     |
                     v
              Entity linking
                     |
                     v
          Ontology alignment layer
                     |
              +------+------+
              |             |
              v             v
        Schema check    Evidence check
              |             |
              +------+------+
                     |
                     v
              Knowledge Graph
```

The ontology provides constraints during extraction.

For example, suppose the LLM extracts:

text

```
Transformer -- located_in --> Substation
```

The ontology confirms that:

- Transformer is an Asset.
    
- Substation is a Location.
    
- `locatedIn` is an allowed relationship.
    
- The subject and object have compatible types.
    

If the LLM produces:

text

```
Transformer -- manufactures --> Substation
```

the system can reject the relationship.

This reduces semantic drift and hallucinated relationships.

ClimateKG and Ontology-Aware KG Construction are particularly relevant examples.

aayushacharya/climatekg · GitHub

+1

### Pattern 3: Schema matching and entity resolution

[mdpi.com](https://www.mdpi.com/2078-2489/13/4/161?utm_source=chatgpt.com)

This is where structured data becomes especially interesting.
![[Pasted image 20261108111939.png]]
Different systems might describe the same concept using different names:

|System A|System B|Semantic concept|
|---|---|---|
|`customer_id`|`client_number`|Customer identifier|
|`birth_dt`|`date_of_birth`|Birth date|
|`org_name`|`company`|Organization name|
|`asset_ref`|`equipment_code`|Asset identifier|

The system needs to determine whether two fields represent:

- The same concept.
    
- A broader or narrower concept.
    
- A related but different concept.
    
- An entirely unrelated concept.
    

This is ontology matching and schema matching.

There are three important operations:

1. Schema matching: determine which columns, tables and properties correspond.
    
2. Entity resolution: determine whether two records refer to the same real-world entity.
    
3. Ontology alignment: determine how concepts and relationships in different ontologies correspond.
    

The 2025 Ontology Matching workshop is particularly relevant here. It includes work on LLM-based matching, retrieval, and uncertainty estimation for entity linking in tabular data.

Ontology Matching 2025

### Pattern 4: Multimodal semantic grounding

[neveropen.tech](https://neveropen.tech/multimodal-rag-made-simple-rag-anything-milvus-instead-of-20-separate-tools/?utm_source=chatgpt.com)
![[Pasted image 20261108112000.png]]

For documents, images, video and audio, the ontology can provide a common identity and semantic context.

Consider a single machine:

|Modality|Extracted information|Ontology connection|
|---|---|---|
|SQL record|Equipment ID 123|`Asset`|
|PDF|Maintenance performed in March|`MaintenanceEvent`|
|Image|Visible equipment and damage|`VisualObservation`|
|Video|Abnormal vibration|`ConditionObservation`|
|Audio|Unusual mechanical noise|`AcousticObservation`|
|Sensor data|Vibration above threshold|`Measurement`|

All these observations connect to the same asset.

The key is to maintain provenance:

- Where did the information come from?
    
- Which document?
    
- Which page?
    
- Which image region?
    
- Which video timestamp?
    
- Which database record?
    
- Which extraction model?
    
- How confident is the extraction?
    

This is particularly important because a visual observation is not necessarily an objectively established fact.

For instance, an image model might identify a crack, but that should remain an observation with evidence and confidence, rather than automatically becoming a verified equipment defect.

### Pattern 5: Ontology + GraphRAG

[medium.com](https://medium.com/graph-praxis/your-ai-is-flying-blind-how-dynamic-ontologies-are-changing-the-game-3b535b169c5e?utm_source=chatgpt.com)
![[Pasted image 20261108112015.png]]
This is where ontology engineering meets modern AI applications.

Traditional RAG:

text

```
Question
   |
   v
Embedding search
   |
   v
Relevant document chunks
   |
   v
LLM
   |
   v
Answer
```

Ontology-aware GraphRAG:

text

```
Question
   |
   v
Intent and entity identification
   |
   v
Ontology interpretation
   |
   +----------------------+
   |                      |
   v                      v
Vector retrieval      Graph traversal
   |                      |
   v                      v
Relevant documents    Structured facts
   |                      |
   +----------+-----------+
              |
              v
        Evidence fusion
              |
              v
        LLM reasoning
              |
              v
       Answer + citations
```

For example:

> What are the maintenance problems associated with transformers manufactured by company X during the last two years?

Vector search might find relevant maintenance documents.

Graph traversal can identify:

- All transformers manufactured by X.
    
- Their associated maintenance events.
    
- Their locations.
    
- Their inspection records.
    
- Their associated documents.
    

The ontology ensures that the query follows meaningful relationships rather than relying exclusively on textual similarity.

An especially relevant ISWC 2026 paper is KARMA: When Knowledge Graphs Still Matter for Retrieval-Augmented Question Answering.

ISWC 2026

## 4. What are the metrics used to measure a good ontology?

This is a very important question because there is no single metric that determines ontology quality.

I would separate evaluation into seven dimensions.

### 4.1. Structural quality

Does the ontology have a good structure?

|Metric|What it measures|
|---|---|
|Class count|Number of defined concepts|
|Property count|Number of relationships and attributes|
|Hierarchy depth|Depth of the class hierarchy|
|Inheritance depth|Complexity of specialization|
|Class density|Relationships between concepts relative to ontology size|
|Circularity|Unexpected cycles in subclass hierarchies|
|Redundancy|Duplicate or equivalent definitions|
|Connectedness|How well the ontology's graph is connected|

Some of these are descriptive statistics, not quality measures in isolation.

For example, having 10,000 classes instead of 1,000 does not mean an ontology is better.

### 4.2. Logical consistency

Can the ontology be interpreted without contradictions?

Important measures include:

- Logical consistency: whether the ontology has a model.
    
- Unsatisfiable classes: concepts that cannot have instances under the axioms.
    
- Contradictory axioms.
    
- Domain/range violations.
    
- Disjoint-class violations.
    
- Constraint violations.
    

Typical tools:

- HermiT.
    
- ELK.
    
- Protégé.
    
- SHACL.
    

For example:

text

```
Person disjointWith Organization

Alice rdf:type Person
Alice rdf:type Organization
```

This creates a logical inconsistency if both types are asserted for the same individual under those axioms.

### 4.3. Semantic correctness

Are the concepts and relationships actually meaningful in the domain?

This is more difficult to measure automatically.

Common evaluation methods:

- Expert assessment.
    
- Precision and recall against a gold-standard ontology.
    
- F1-score.
    
- Semantic similarity.
    
- Taxonomic similarity.
    
- Correctness of class definitions.
    
- Correctness of property domain and range.
    

For ontology alignment, common metrics are:

Precision=TPTP+FPPrecision = \frac{TP}{TP+FP}

Recall=TPTP+FNRecall = \frac{TP}{TP+FN}

F1=2Precision⋅RecallPrecision+RecallF1 = 2\frac{Precision \cdot Recall}{Precision+Recall}

Where:

- TP = correct mappings.
    
- FP = incorrect mappings.
    
- FN = missing mappings.
    

These are particularly useful for measuring how well two ontologies are aligned.

### 4.4. Competency question coverage

One of the most useful practical measures

A competency question (CQ) is a question that the ontology should be able to answer.

For example:

- Which assets belong to a particular location?
    
- Which maintenance activities were performed on an asset?
    
- Which documents mention a particular component?
    
- Which suppliers manufacture a given class of equipment?
    
- Which incidents occurred during a particular time period?
    

The ontology should support these questions.

A simple metric is:

CQ Coverage=Competency questions answerableTotal competency questionsCQ\ Coverage = \frac{\text{Competency questions answerable}} {\text{Total competency questions}}

You can also measure:

- CQ answer accuracy.
    
- CQ query executability.
    
- CQ completeness.
    
- CQ semantic correctness.
    
- Query response time.
    

The CQ4OE benchmark is especially relevant because it provides a framework for assessing ontology generation from competency questions.

oeg-upm.github.io

+1

### 4.5. Data integration quality

This is particularly important when connecting SQL, documents and multimedia.

|Metric|Meaning|
|---|---|
|Schema matching precision|Correct column/property mappings|
|Schema matching recall|Percentage of expected mappings found|
|Entity resolution precision|Correctly identified duplicate entities|
|Entity resolution recall|Percentage of matching entities identified|
|Mapping coverage|Percentage of source fields mapped to ontology concepts|
|Data completeness|Percentage of required information populated|
|Referential integrity|Validity of entity relationships|
|Provenance coverage|Percentage of facts with traceable origins|

I would also add a metric called cross-modal grounding accuracy.

For example:

What percentage of extracted facts from PDFs, images and videos are correctly connected to the corresponding structured entities?

This is especially valuable for multimodal enterprise knowledge graphs.

### 4.6. Ontology maintainability and evolution

A good ontology should remain useful as the domain changes.

Some useful metrics:

- Change propagation.
    
- Number of breaking changes.
    
- Version compatibility.
    
- Percentage of mappings preserved after updates.
    
- Time required to incorporate new concepts.
    
- Number of deprecated concepts.
    
- Reuse of existing ontologies.
    
- Backward compatibility.
    

You also want to measure how much human effort is needed to maintain it.

### 4.7. Operational and AI performance

Finally, the ontology should improve the systems that consume it.

Possible metrics:

- Retrieval Precision@K.
    
- Recall@K.
    
- Mean Reciprocal Rank (MRR).
    
- Normalized Discounted Cumulative Gain (NDCG).
    
- Answer correctness.
    
- Hallucination rate.
    
- Citation accuracy.
    
- Query latency.
    
- Cost per successful query.
    
- Performance improvement over non-ontology baselines.
    

For multimodal applications, include:

- Image-to-entity alignment accuracy.
    
- Text-to-entity alignment accuracy.
    
- Audio-to-entity alignment accuracy.
    
- Cross-modal retrieval Recall@K.
    
- Temporal and spatial alignment accuracy.
    

Important: these are system-level metrics, not intrinsic ontology-quality metrics. A good ontology can be used by a poor retrieval system, and a good retrieval system can work with a mediocre ontology.

## 5. Which metrics would I actually use?

For a real enterprise ontology, I would not optimize a single score. I would create a quality scorecard.

Here is a proposed evaluation framework:

|Dimension|Suggested metric|Target|
|---|---|---|
|Structural|Duplicate concepts|As low as possible|
|Logical|Unsatisfiable classes|0|
|Semantic|Expert-validated F1|Above 0.90|
|Coverage|Competency question coverage|Above 0.90|
|Integration|Schema mapping F1|Above 0.90|
|Entity resolution|Entity matching F1|Above 0.95|
|Provenance|Facts with traceable evidence|Above 0.95|
|Multimodal|Cross-modal grounding accuracy|Above 0.90|
|Operational|Query answer accuracy|Above 0.90|
|Maintainability|Breaking changes per release|As low as possible|

These are suggested engineering targets, not universal research standards. Thresholds should be calibrated to the domain and the cost of errors.

I would also create a weighted quality score:

Q=∑i=1nwimiQ = \sum_{i=1}^{n} w_i m_i

Where:

- mim_i is a normalized quality metric.
    
- wiw_i is its importance.
    
- The weights sum to 1.
    

For example:

|Dimension|Weight|
|---|---|
|Semantic correctness|25%|
|Logical consistency|15%|
|Competency question coverage|20%|
|Integration quality|15%|
|Provenance|10%|
|Maintainability|10%|
|Operational performance|5%|

I would keep these dimensions visible separately as well. A weighted average can hide a catastrophic failure in one dimension.

For instance, an ontology with excellent structural quality but poor semantic correctness should not receive a high overall rating.

## 6. The research gap I find particularly interesting

There is an important distinction between three problems:

Problem 1

Ontology learning

Can we automatically discover concepts, classes, properties and relationships from existing data?

Problem 2

Ontology grounding

Can we connect information extracted from heterogeneous sources to the correct ontology concepts and real-world entities?

Problem 3

Ontology evaluation

Can we objectively measure whether the resulting semantic model is complete, correct, useful and maintainable?

The literature is making progress on each problem, but a unified evaluation framework spanning all three is still missing.

The 2026 systematic literature review by Li, Garijo and Poveda-Villalón is particularly useful here. It identifies inconsistent datasets, evaluation metrics and experimental workflows as significant obstacles to reproducible ontology engineering research.

journals.sagepub.com

## 7. What architecture would I investigate?

If I were designing a modern system combining structured enterprise data with documents and multimedia, I would investigate this architecture:
![[Pasted image 20261108112036.png]]

[nextpageit.com](https://www.nextpageit.com/blog/knowledge-representation-rag-systems?utm_source=chatgpt.com)

The components would be:

|Layer|Responsibility|Technologies to investigate|
|---|---|---|
|Data ingestion|SQL, APIs, files, multimedia|Airbyte, Python, Kafka|
|Document understanding|Parsing, OCR, extraction|Docling, Unstructured, multimodal LLMs|
|Semantic extraction|Concepts and relationships|OntoGPT, LLM agents|
|Ontology management|Classes, properties, axioms|Protégé, OWL, RDF|
|Entity resolution|Resolve equivalent entities|Embeddings, LLMs, record linkage|
|Graph storage|Store semantic relationships|GraphDB, Stardog, Neo4j|
|Validation|Semantic and structural constraints|SHACL, OWL reasoners|
|Vector retrieval|Search unstructured content|Qdrant, Milvus, pgvector|
|Reasoning|Semantic query and traversal|SPARQL, GraphRAG|
|Evaluation|Measure quality and usefulness|BURR, CQ4OE, custom benchmarks|

The most important design principle would be:

Keep the ontology, the knowledge graph, and the original source data as separate but connected artifacts.

For example:

- Ontology: defines what an Asset, Document, Inspection and Observation mean.
    
- Knowledge graph: stores the actual assets, inspections and relationships.
    
- Source repository: stores the original PDFs, images, videos and database records.
    
- Vector index: stores searchable representations of the unstructured content.
    
- Provenance layer: records exactly where each assertion came from.
    

This avoids the common mistake of trying to turn every document chunk into an ontology class or every extracted fact into an unquestioned truth.

## 8. My recommended reading and implementation order

If you want to investigate this area seriously, I would prioritize these resources:

First: Understand the research landscape

1. [LLMs for Ontology Engineering: Systematic Literature Review](https://journals.sagepub.com/doi/10.1177/22104968261465514?utm_source=chatgpt.com) 
    
2. [LLMs4OL 2026 Challenge](https://sites.google.com/view/llms4ol2026/accepted-papers?utm_source=chatgpt.com) 
    
3. [Ontology Matching 2025](https://ceur-ws.org/Vol-4144/?utm_source=chatgpt.com) 
    

Second: Understand data integration

4. [BURR](https://doi.org/10.1145/3769770?utm_source=chatgpt.com) 
    
5. [Retrieval-Augmented Generation of Ontologies from Relational Databases](https://link.springer.com/book/10.1007/978-3-032-42015-2?utm_source=chatgpt.com) 
    
6. [ClimateKG](https://github.com/aayushacharya/climatekg?utm_source=chatgpt.com) 
    

Third: Understand LLM-based ontology engineering

7. [Extended NeOn-GPT](https://journals.sagepub.com/doi/10.1177/22104968261453138?utm_source=chatgpt.com) 
    
8. [Ontology-Aware Prompting](https://journals.sagepub.com/doi/10.3233/SSW260009?utm_source=chatgpt.com) 
    
9. [OntoGPT](https://github.com/monarch-initiative/ontogpt?utm_source=chatgpt.com) 
    

Fourth: Learn how to measure quality

10. [CQ4OE Benchmark](https://oeg-upm.github.io/cq4oe-benchmark/leaderboard/index.html?utm_source=chatgpt.com) 
    
11. [OntologyBench](https://aclanthology.org/2026.emnlp-main.595/?utm_source=chatgpt.com) 
    
12. [BURR evaluation methodology](https://doi.org/10.1145/3769770?utm_source=chatgpt.com) 
    

## 9. Three research questions I would pursue

If the objective is to identify a promising research or engineering direction, I would investigate these:

RQ1 — Can we automatically construct a unified ontology from structured and unstructured sources?

Given relational databases, documents, images, audio and videos, can an LLM-based system discover a common conceptual model while preserving source-specific semantics?

RQ2 — How can we measure semantic consistency across modalities?

Suppose a SQL record says an asset is located in building A, a PDF says building B, and an image classifier identifies another location.

How do we measure whether the ontology-grounded graph preserves the conflict, resolves it correctly, and retains the evidence?

RQ3 — Can ontology quality be measured through downstream task performance?

Can we demonstrate that an ontology improves:

- Entity resolution.
    
- Cross-source information retrieval.
    
- GraphRAG answer accuracy.
    
- Evidence traceability.
    
- Reasoning over complex relationships.
    

This last question is particularly interesting because it connects traditional ontology engineering metrics with actual AI system performance.

## Final perspective

I would summarize the research landscape this way:

|Research direction|Maturity|
|---|---|
|LLM-assisted ontology generation|Growing rapidly|
|Relational database → ontology|Developing, with new benchmarks|
|Ontology-guided document extraction|Growing rapidly|
|Ontology matching and entity resolution|Established, increasingly LLM-assisted|
|Multimodal knowledge graph alignment|Active research|
|Ontology + GraphRAG|Rapidly emerging|
|Unified multimodal ontology evaluation|Significant open research problem|

My strongest recommendation is to investigate ontology-grounded multimodal knowledge graphs, with provenance and competency-question-based evaluation.

That combination addresses a particularly important problem: how to turn disconnected enterprise data into a semantically coherent, queryable and verifiable representation of the real world.

It is also a much more interesting research problem than simply generating OWL files with an LLM.

One further direction worth exploring is whether we can develop a benchmark that evaluates an ontology across four independent dimensions: schema correctness, cross-source entity alignment, evidence grounding and downstream reasoning. That would fill a meaningful gap between BURR, CQ4OE and multimodal knowledge graph evaluation.