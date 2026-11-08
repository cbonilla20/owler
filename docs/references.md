# Owler: references to follow up

> Reading list, not part of the running system. Nothing here has been opened or verified.

Only items tied to a decision in `adjudication.md`. The four "top 10 papers/repos" lists from the first council round are intentionally not carried over.

**Verification status.** Every item below was cited by a council answer. I have not opened any of them. Read each before relying on it. Descriptions are the council's, not mine.

| Decision it informs | Item | Source in council files | What to check |
|---|---|---|---|
| D2/D6: deterministic mapping first; relational-to-ontology evaluation | BURR, benchmark for ontology learning from relational databases (54 scenarios, mapping-based metric) | meta answers (B, Qwen) | Does the mapping-based metric suit our tabular-artifact mapping? |
| Metric: CQ coverage; CQ regression for schema proposals | CQ4OE benchmark, competency-question-based ontology evaluation: https://oeg-upm.github.io/cq4oe-benchmark/ | meta answer (B) | How CQs are formalised (SPARQL/SHACL) and scored |
| Metric: CQ coverage | Bench4KE, automated competency-question generation benchmark | meta answer (Gemini) | Whether to generate CQs automatically for our 25 |
| Gate after extraction (S2 checks S1 output) | EMNLP paper on correcting ontology violations after extraction: https://aclanthology.org/2026.emnlp-main.595/ | fup-1 answer (B) | Confirm it exists and says this; B's date and wording are unverified |
| Schema-constrained extraction; post-extraction correction | https://aclanthology.org/2026.aacl-long.252/ | meta answers | Identify the paper; relevance unknown |
| Structural/pitfall metrics (optional, secondary) | OOPS! (pitfall scanner), OntoQA, OQuaRE; Burton-Jones et al. semiotic metrics suite; quality dimensions survey https://link.springer.com/chapter/10.1007/978-3-030-86970-0_23 | meta answers (Gemini, Grok) | Which, if any, are cheap to run on a ~15-class schema |
| Metric: reuse of existing vocabularies (D6 seed schema) | WiseOWL: https://arxiv.org/html/2604.12025v1 | meta answer (Grok) | Whether its descriptiveness metrics apply to our seed schema |
| D1: S1 as soft class regions | Gärdenfors, Conceptual Spaces; the dual-process ontology work D drew on | fup-1 answer (D) | D gave no citation. Find the actual paper before deciding on any prototype model |
| D4/typicality estimator | k-NN density / SVDD for novelty detection (general ML literature) | critique, not council | Pick one standard reference if D-4 favours it |
| Provenance primitive | W3C PROV-O, the PROV Primer | fup-1 answer (B) | Standard; used as vocabulary only |
| Constraint gate | W3C SHACL Recommendation | all answers | Standard; check the SHACL-SPARQL part if cross-entity constraints are needed |
| Tabular mapping | W3C R2RML / Direct Mapping | cost answers (F) | Whether a hand-written mapper is simpler than R2RML for our sources |

## Not to chase (quarantined in `adjudication.md`)

EvoOntology, Large Ontology Models, ontology-as-kernel, Neo4j Ontology Graph Spec, the "178-paper neuro-symbolic survey", BIKG/Skywise as production evidence. Chase one only if a decision starts to depend on it.

---

## Added 2026-11-08: reference systems missing from the council research

The user pointed out that neither of these appeared in any council answer. Both are Apache-2.0 enterprise systems and are the closest public analogues to what Owler should grow into. Read the AWS docs directly (`external-docs/content/` in its repo). The NVIDIA description comes from a fetch-tool summary of its README and still needs a direct read.

| Decision it informs | Item | What it shows / what to check |
|---|---|---|
| D2, D6: alignment, propose-only | AWS Context Ontology Accelerator: https://github.com/aws/context-ontology-accelerator (docs site https://aws.github.io/context-ontology-accelerator/; the `#/ontologies` page is client-rendered, so read `external-docs/content/ontologies.md`) | Two induction strategies: `table_to_ontology` (OWL + R2RML) and `unstructured_lexical_graph` (OWL + SKOS, flat classes, no mappings). Proposals are reviewed and accepted by a human. Grounding modes `NONE`/`STANDARD`/`ENHANCED`: exact name match, then embedding score (>= 0.95 exact, >= 0.80 high confidence, >= 0.50 ambiguous), then an LLM reranker that rejects same-name-different-meaning matches (example: Dublin Core "Policy" vs insurance "policy"). Close to our alignment flow (exact key, top-k embeddings, LLM tie-break); its thresholds are a starting point to compare against ours. |
| D-11 distribution | Same repo | Namespaces with role-based access, Cedar policies, Smithy API contracts, Neptune graph, Ontop virtual knowledge graph, HermiT/ELK reasoners, MCP server, Java 17+ required. Note: it uses DL reasoners, which our D3 verdict excludes for the MVP. Revisit at scale. Check: whether it keeps assertion-level provenance (not seen). |
| D2, metrics, agent access | NVIDIA Auto Ontology: https://github.com/NVIDIA/auto-ontology | Ontology induced from SQL metadata and sample values only (tabular); humans certify terms; read-only MCP tools (FastMCP); `check_answerable` tells the agent when the ontology cannot answer; Postgres + pgvector; four model roles (reasoning, non-reasoning, embedding, rerank) through OpenAI-compatible endpoints; evaluation points to a separate text-to-SQL benchmark repo (ontology-sql-eval, BIRD) with no numbers on the page. Maps to our CQ coverage metric and to a possible "unanswerable" signal. Check against the repo directly. |

Observation: both build from tabular metadata or from documents separately; neither page showed a unified assertion-with-evidence model across both, which is what Owler's bridge is for. Confirm before claiming this as a differentiator.
