# Owler: references

> Reading list tied to decisions. **Checked on 2026-11-08** against the live page (ACL Anthology, arXiv, Crossref, GitHub, ACM via search) and, for code use, against `src/`.
> "Checked" means the item exists and its page or abstract says what the row claims. It does not mean the full paper was read.

Only items tied to a decision in `decisions.md` or `adjudication.md`. D1 (S1 typicality: Gärdenfors' Conceptual Spaces, k-NN density, SVDD) is still an open question in `open-questions.md`, so those items are left out until it is decided.

## 1. Standards the code uses

| Item | Decision | Status | How Owler uses it |
|---|---|---|---|
| W3C SHACL Recommendation | 6, 8 (delta gate, shapes compiled from `schema.yaml`) | **Used** | `pyshacl` validates each candidate and its 1-hop neighbourhood (`src/owler/s2.py`), and the evaluator reuses it (`evaluate.py`). |
| RDF / RDFS via `rdflib` | 5, adjudication D3 (no OWL-DL) | **Used** | Graph projection for SPARQL; `rdfs:subClassOf` triples go into every delta so `sh:class` honours the hierarchy (`schema.py`). |
| W3C PROV-O, schema.org, Dublin Core | adjudication D6, 38 | **Used in the SPARQL view** (decision 38) | `same_as` in `schema.yaml` maps classes and predicates (`dcterms:title`, `dcterms:creator`, `dcterms:replaces`, `dcterms:requires`, `prov:Agent`, `schema:Person`, `prov:Activity`). Each assertion is a `prov:Entity` that `prov:wasDerivedFrom` its evidence, which `prov:wasQuotedFrom` its source. The store keeps its own terms; the classes themselves are still Owler's own (`o:`), not imported. |
| W3C R2RML / Direct Mapping | 7 (mappers are Python functions) | **Not used, by decision** | S0 mappers are plain Python (`<domain>/mappers.py`). R2RML is the alternative that was not chosen. |

## 2. Papers

| Decision it informs | Item | Status | What it actually says |
|---|---|---|---|
| D2 (deterministic S0 before S1), 7 | **Burr: A Benchmark for Ontology Learning from Relational Databases.** Laskowski, Hladik, Portisch, Panse, Naumann. Proc. ACM Manag. Data 3(6), art. 305, Dec 2025 (SIGMOD 2026). https://dl.acm.org/doi/10.1145/3769770 | **Checked** (abstract and a secondary summary) | 54 scenarios, mapping-based F1 for classes, relations, attributes. Compares rule-based systems, an LLM system and three LLMs with four prompting strategies. The RIGOR paper (arXiv 2506.01232) summarises the result: LLM methods are below rule-based ones on mapping precision and recall. **Supports** decision D2: rules for structured data, the model only for prose. |
| 6 (gate after extraction), 18 (support check) | **Ontology-Guided Knowledge Graph Construction from Structured Metadata and Climate Science Publications.** Acharya, Zhang, Dragut, Latecki. AACL-IJCNLP 2026, pp. 5615–5642. https://aclanthology.org/2026.aacl-long.252/ | **Checked** (abstract) | The closest published analogue to Owler's pipeline: an LLM extracts triples **with textual evidence**, then multistage agents check ontology conformance and entity linking. 98.96% of 23,327 validated triples were judged correct; LLM-vs-human κ 0.64–0.70. Differences: they use an LLM as the verifier; Owler's gate is deterministic (SHACL) and only the support check uses a model. |
| 6 (gate after extraction) | ~~EMNLP paper on correcting ontology violations after extraction~~ https://aclanthology.org/2026.emnlp-main.595/ | **Wrong citation** | That ID is *OntologyBench: Can Dense Retrieval Satisfy Structured Biomedical Constraints?* (Zhang, Wasserman, Zhu), a biomedical retrieval benchmark. It says nothing about correcting extraction output. Do not cite it for the gate. Use the AACL paper above instead. |
| Metric: competency-question coverage (gold `cqs.yaml`), D4 regression | **CQ4OE**, benchmark for LLM-assisted ontology generation from CQs. Ontology Engineering Group, UPM. https://oeg-upm.github.io/cq4oe-benchmark/ (Zenodo 10.5281/zenodo.20080309) | **Checked** | Tasks CQ2Term and CQ2Onto; CQs are natural language annotated with explicit/implicit/derived terms; one score dimension is `CQCoverage`. **Differs from Owler:** they score a generated *ontology*; Owler formalises each CQ as a SPARQL query and checks that the *store* answers it. Same idea, different object. |
| Metric: CQ coverage (automatic CQ generation) | **Bench4KE: Benchmarking Automated Competency Question Generation.** Ciancarini, Lippolis, Nuzzolese, Presutti, Ragagni. ESWC 2026 (LNCS). https://arxiv.org/abs/2505.24554, code https://github.com/fossr-project/ontogenia-cini | **Checked** | Gold CQs from 17 ontology projects, similarity metrics, 6 LLM CQ generators compared. Relevant only if Owler generates CQs automatically; today the 25 CQs are hand-written. |
| D6 (seed schema reuse) | **WiseOWL: A Methodology for Evaluating Ontological Descriptiveness and Semantic Correctness for Ontology Reuse and Ontology Recommendations.** Dalal, Baloch, Lin, Masci, Jagodnik, Kucuk McGinty. arXiv 2604.12025, Apr 2026 | **Checked, claim corrected** | It does **not** measure vocabulary reuse. It scores one ontology on documentation coverage, label-definition alignment (embeddings), interconnectedness and hierarchy balance, to help choose an ontology to reuse. Weak link to D6. |
| Structural metrics (optional, not adopted) | **Analysis of Ontology Quality Dimensions, Criteria and Metrics.** Wilson, Goonetillake, Indika, Ginige. ICCSA 2021, LNCS. DOI 10.1007/978-3-030-86970-0_23 | **Checked** (Crossref metadata) | A survey of quality dimensions. OOPS!, OntoQA, OQuaRE and Burton-Jones' semiotic suite were cited with it; they are well known but **not checked** here, because no decision uses structural metrics. |

## 3. Reference systems

| Decision it informs | Item | Status | What it shows |
|---|---|---|---|
| 9 (entity-matching thresholds), D4 (propose-only) | **AWS Context Ontology Accelerator**, Apache-2.0. https://github.com/aws/context-ontology-accelerator (read `external-docs/content/ontologies.md`) | **Checked** in the repo docs | Strategies `table_to_ontology` (OWL + R2RML) and `unstructured_lexical_graph` (OWL + SKOS). Grounding `STANDARD`: exact name, then embedding score — `exact` ≥ 0.95, `high_confidence` ≥ 0.80 (configurable), `ambiguous` ≥ 0.50, else novel. `ENHANCED` (default) adds an LLM reranker that rejects same-name-different-meaning matches. Every induction is a **pending proposal** a person accepts. Our decision 9 uses the same 0.95 / 0.80 cut points. |
| Differentiator claim | Same repo, `bridge_to_tables` strategy | **Checked — corrects our earlier note** | AWS **does** link documents and tables: the bridge copies meaning found in documents onto table and column definitions, as a pending proposal. Our earlier note ("neither links both") was wrong. What still differs: the AWS bridge works on the schema (class and column definitions); Owler stores individual facts, each with a verbatim quote, anchor and time columns. No per-assertion provenance was seen in the AWS docs. |
| 10 (MCP tools), CQ metric | **NVIDIA Auto Ontology**, Apache-2.0. https://github.com/NVIDIA/auto-ontology | **Checked** (README) | Ontology drafted from SQL metadata and sampled values; people certify names, descriptions and SQL attributes. Read-only MCP tools including `check_answerable`. PostgreSQL 17 + pgvector. Four model roles (`REASONING`, `NON_REASONING`, `EMBED`, `RERANK`). No results on the page; evaluation lives in a separate BIRD text-to-SQL repo. Tabular only: no document extraction. |

## 4. What changed after checking

1. The gate citation was wrong (EMNLP 595). The AACL 252 paper is the real, and closer, related work.
2. Decision D6 says the seed schema reuses PROV-O, schema.org and Dublin Core terms. The code did not. Fixed in the SPARQL view by decision 38; the store keeps its own terms.
3. "Owler links documents and tables; AWS does not" is false. The defensible claim is narrower: per-fact evidence (quote + anchor + time) from both sources in one store.
4. WiseOWL is about choosing an ontology, not measuring reuse.

## Not to chase (quarantined in `adjudication.md`)

EvoOntology, Large Ontology Models, ontology-as-kernel, Neo4j Ontology Graph Spec, the "178-paper neuro-symbolic survey", BIKG/Skywise as production evidence. Chase one only if a decision starts to depend on it.
