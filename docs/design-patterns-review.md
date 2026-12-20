# Review of the design-patterns ideas (2026-11-08)

Each idea was checked against the decisions already taken, the current code and what I measured. "Adopted" means it is in the code and tested. The note that listed the ideas is not in the repository; each row names its idea.

| Idea | Verdict | Why |
|---|---|---|
| Role-decoupled config (roles -> engines, one file) | **Adopted** as `models.yaml` + `src/owler/roles.py` | Model choice was spread over env vars, CLI flags and `config.json`; a stale `owler init` default even reset the model to the 2B one. Roles are `s1_extractor`, `embedder`, `categorizer`. Swapping a model is one line under `roles`. |
| Driver chosen by a dotted import path (`driver: "owler.providers.mlx.MLXStructuredDriver"` + `importlib`) | **Changed** to a fixed registry of engine kinds | A config file that names an import path can make the process load arbitrary code. Kinds are `openai_chat`, `openai_embeddings`, `hash`, `transformers_classifier`, `none`; anything else is rejected (tested). |
| `S1CandidateQuad.modality` (factual / hypothetical / counterfactual / negated) + `ModalityFilter` | **Adopted** | Measured: it removed the false positive that Qwen produced (`Auth proxy dependsOn MCP server`, from "would have depended ... but will not be built") and also caught "The Review queue does not depend on the Query engine". Neither is a gold fact, and no gold fact was routed away (recall did not drop). Non-factual candidates go to the proposals queue with reason `non_factual:<modality>`. |
| Typed pipe-and-filter before the database | **Adopted** as `src/owler/pipeline.py` | The checks were inline in `Engine.commit`. Now each is a small filter with one reason string: `ModalityFilter`, `SelfLoopFilter`, `QuoteGroundingFilter`. The first rejection wins. The stateful steps (entity resolution, SHACL delta gate, categorizer support) stay in the engine because they need the database. |
| `SelfLoopFilter` | **Adopted** | `ADR-3 supersedes ADR-3` used to reach the categorizer and be rejected as "low_support"; it is now rejected up front as `self_reference`. |
| `VerbatimGroundingFilter` using `quote in chunk` | **Adopted, with our matcher** | Reuses `locate_quote` (whitespace and case tolerant) because the stored evidence anchor needs the same offsets. |
| Sanitizer and Pydantic deserializer as separate filters | Not needed | JSON-schema decoding plus `_parse_json` + `jsonschema` validation (free mode) already cover them. |
| `confidence_score` field in the candidate | **Rejected** | Decision 15: self-reported confidence is never used. The ranking comes from the categorizer probability (`s1_rank`). |
| Zero-daemon, in-process `mlx-lm` + Outlines, no oMLX | **Not adopted** | Decision 2: oMLX is the runtime and you manage it; a second in-process copy would load the same weights twice. The Outlines MLX path is unverified here. The registry makes an in-process engine a new `kind` later. |
| `fastembed` / BGE-M3, `llama_cpp` Qwen GGUF, Ollama example | Not adopted | `embeddinggemma-2` already works through oMLX; none of these was installed or tested. |
| SQLite WAL + `sqlite-vec` + FTS5 | Obsolete | Storage is DuckDB + Parquet (decision 4). |
| `max_unified_memory_gb` ceiling | Not adopted | I have no reliable memory reading (oMLX RSS undercounts MLX weights), so a ceiling would warn on bad data. |
| `owler doctor --offline` asserts no sockets | **Adopted in part** | `doctor` now fails the `model_roles` check if any configured model endpoint is not loopback. It does not trace sockets. |
| Claim "Nemotron: ~4 GB, trained on structured JSON extraction" | Partly checked | Weights are 5.3 GB on disk. The structured-output claim is the document's; what I measured is below. |

## Measured effect (Nemotron-3.5-Bolt-E4B, live, same fixtures, single run)

| | before | after modality + filters |
|---|---|---|
| S1 precision | 0.952 (20/21) | **1.000 (21/21)** |
| S1 recall | 0.833 | 0.875 |
| Categorizer AUC | 0.917 | 0.965 |
| Competency questions | 84% | 84% (cq09, cq15, cq19 still fail on missed facts) |
| Non-factual candidates routed | n/a | 2 |

Recall moved by one fact and the prompt also changed, so treat that part as noise. The precision gain comes from the two routed candidates.
