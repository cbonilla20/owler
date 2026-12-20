# Owler: environment and runtime decisions

Decisions that hold for **one machine and one set of model builds**, not for Owler as a product: which inference server runs, which model fills each role (`s1_extractor`, `s1_discoverer`, `embedder`, `categorizer`), how they fit in memory, and the benchmarks that chose them. They are circumstantial: re-measure when the machine, the server or a model build changes. The product decisions (engine, schema, gate, review, tools) are in `../decisions.md`; how a machine is described to Owler (profiles, engine kinds, `models.yaml`) is decision 52 there.

Numbering is shared with `../decisions.md`, so "decision 51" means the same entry everywhere. A new entry takes the next free number across both files. Where one decision had a product part and a runtime part, the product part stays in `../decisions.md` and the runtime part is here under the same number.

Machine at the time of writing: Apple M4, 36 GB unified memory, oMLX, profile `profiles/m4-omlx.yaml`. The golden-set numbers come from small fixtures (24, later 63 gold facts) and mostly single live runs: treat differences of one or two facts as noise.

## Inference server and first models (2026-11-08)

| # | Decision | Reason |
|---|---|---|
| 2 | **Inference runtime: oMLX** at `http://localhost:8999/v1` (OpenAI-compatible), key from env `OWLER_LLM_KEY`. Default S1 model: `LFM3-Omni-2B`. Tested: follows a JSON schema, ~84 tok/s | D-1 | Already running; no extra daemon |
| 3 | **Embedder: `embeddinggemma-2` via oMLX** `/v1/embeddings` (768 dims; tested: "Acme Corp" vs "Acme Corporation, Inc." = 0.97 cosine). The pluggable interface and the hashing fallback are product decision 3 | Real model available on the same server |

## Categorizer model

| # | Decision | Reason |
|---|---|---|
| 16 | **The categorizer is `Decision-2.0-Sol-2B`.** oMLX cannot serve it (it lists the model but fails to load: "No safetensors found"; weights are in `backbone/` plus `decision_head.safetensors`). It runs in-process via `transformers>=5.17` + `torch` with `trust_remote_code=True` from the local directory. Tested standalone: issue triage `bug` 0.99, regression yes 0.94; ~9 s load, ~8 s first call on CPU with reference kernels. The categorizer role itself is product decision 16 | Gives probabilities instead of LLM self-reported confidence |
| 17 | **Generation stays on oMLX `LFM3-Omni-2B`** (JSON-schema extraction). The categorizer deps are regular dependencies (an optional extra was dropped by `uv run` re-syncs): torch, transformers (moved to extras by decision 52) | Keeps generation on the running server |
| 27 | **`Decision-2.0-Sol-2B` runs on the Apple GPU (`device: auto` -> mps)**, with a loud fallback to cpu. Identical probabilities to cpu on a 3-question probe; 8.1 s -> 0.1-0.2 s per call after a one-time ~2 s warm-up | Measured, no accuracy change |
| 51 | **Categorizer: the 4-bit MLX conversion `moritalous/Decision-2.0-Sol-2B-MLX-4bit` (engine kind `mlx_classifier`, `sol_mlx` in `models.yaml`), at the maintainer's direction (2026-11-12).** The backbone runs in MLX through the `mlx_decision.py` runner shipped with the model; head, tokenizer and answer code are the original `decision2` files in its `decision/` folder (read: no network, exec, subprocess or pickle use; the files that differ from the original are CUDA/ROCm kernels, never run on a Mac). It needs `trust_remote_code: true`, and loads from local folders only (`HF_HUB_OFFLINE`). The float32 engine stays as `sol` (`transformers_classifier`). **The categorizer cache key now includes the model folder name**, so answers recorded with one categorizer are never replayed for another; the categorizer entries of `s1_cache.jsonl` were re-recorded with MLX (S1 entries unchanged) | Measured on software-gold50 with S1 replayed and the categorizer live, `scripts/measure_memory.py`, float32 vs MLX: Owler process peak **13.3 -> 6.5 GB**, system wired peak 17.2 -> 12.5 GB, demo 38 -> 16 s. Two MLX runs gave identical answers on all 220 calls (the runner's shared-prefix path is deterministic). Quality: every `gold.yaml` floor passes; S1 precision 0.948 -> 0.944, **S1 recall 0.873 -> 0.810** (4 true `affects` facts fall below `support_min` 0.5), categorizer AUC 0.892 -> 0.888, triage accuracy 0.944 -> 0.939, **coverage 0.667 -> 0.611**, CQs unchanged (21/25). 4-bit lowers P(yes) by about 0.05-0.1 on facts float32 already scored near the thresholds; thresholds are not re-tuned here (that would fit them to the set they are scored on) |
| 73 | **`triage_min` 0.65 for the 4-bit categorizer engines (`sol_mlx_http`, `sol_mlx` in `profiles/m4-omlx.yaml`, and the replay profile `recorded-with.yaml`); float32 `sol` keeps 0.70; `support_min` stays 0.5 (product part in `../decisions.md`).** Golden triage, 54 issues: at 0.70, 33 labelled (31 right); 0.65, 37 (35 right); 0.60, 42 (40 right). Coverage 0.611 -> 0.685 (float32 had 0.667), accuracy 0.939 -> 0.946, no new wrong label. 0.65 sits in a gap of scores (0.62-0.69); 0.60 would cut through four issues scored exactly 0.60, one of them wrong | Decision 51 lost 3 triage labels to the 4-bit model's lower scores. Measured only on the golden set (no real-data trial has a triage class), 54 issues, one run: a small sample. The two confident wrong labels (0.80, 0.87) stay at any threshold, so cq25 still fails |

Security note: `trust_remote_code=True` executes the Python bundled in the model directory. I scanned it (`modeling_decision2.py`, `decision2/`, 15 files) for network, subprocess, `eval/exec` and pickle use and found none. The model path is a config value, not downloaded at runtime, and loading is offline.

## Generator choice and benchmarks

Left open by the 2026-11-08 build and answered by the runs below:
- Whether `LFM2.5-24B-A2B` or `Qwen3.6-35B-A3B` (also served) would raise S1 recall; `llm_model` is a config value, so this is one experiment away.

Same fixtures, same categorizer, three generators (live, single run each; the sample is small, so treat differences of one or two facts as noise):

| Generator | S1 precision | S1 recall | CQ coverage | Categorizer AUC |
|---|---|---|---|---|
| LFM3-Omni-2B | 0.85 | 0.46 | 74% | 0.96 |
| LFM2.5-24B-A2B (4-bit) | 0.69 | 0.38 | 74% | 0.91 |
| Qwen3.6-35B-A3B (oQ4e) | 0.95 | 0.88 | 90% | 0.91 |

| # | Decision | Reason |
|---|---|---|
| 19 | **Default S1 generator is `Qwen3.6-35B-A3B-oQ4e-mtp`** (superseded by #21) (override with `OWLER_LLM_MODEL`; `LFM3-Omni-2B` still works and its answers stay in `s1_cache.jsonl`) | Only model that extracted `dependsOn` (11 of 11 gold) and handled the supersession traps; run time was similar to the 2B model |

Remaining errors with the default generator: one false positive, `Auth proxy dependsOn MCP server` (ADR-12 says it "would have depended ... but will not be built"; the support check scored it 0.88), and three misses (ADR-8 affects MCP server, ADR-13 affects Gate, ADR-14 affects Mapper registry). cq15 (transitive `dependsOn+`) and cq19 fail because of those misses. The `#20` triage label is a judgment call ("docs request" labelled `question`).

### Lighter generators (2026-11-08, same fixtures, single live runs)

| Generator | Disk | S1 precision | S1 recall | CQ | Run time |
|---|---|---|---|---|---|
| Qwen3.6-35B-A3B (oQ4e) | 20 GB | 0.955 (21/22) | 0.875 | 90% | 271 s |
| NVIDIA-Nemotron-3.5-Bolt-E4B (oQ4e) | 5.3 GB | 0.952 (20/21) | 0.833 | 84% | 239 s |

Nemotron differs from Qwen by one true fact (20 vs 21 of 24), so quality is equivalent at this sample size. It misses `Query engine dependsOn Storage layer`, so cq09 fails along with cq15 and cq19. It did not fall for the hypothetical `Auth proxy` trap that Qwen did, but it accepted one wrong fact (`ADR-7 affects "system of record"`). `ADR-8 affects MCP server` passed the support check at 0.52, barely above the 0.5 floor.

Not usable: `SenseNova-Loop-9B-Preview-MLX-8bit` (oMLX refuses to load it until Trust Remote Code is enabled for it; the user dropped it) and `TwIL-8B-MLX-4bit` (a reasoning model: schema-constrained decoding makes it answer `{"facts": []}`; unconstrained it extracted well but needs ~50 s per chunk; the user dropped it). Reasoning models can be driven with `OWLER_LLM_JSON=free`.

Memory was not measured reliably: the oMLX process RSS reads 5-8 GB for both runs because MLX weights live in Metal allocations that RSS undercounts (Qwen's 20 GB weights show as 5.3 GB). Use disk size as the proxy until a proper measurement (`vm_stat` / Activity Monitor during a run) is done.

| # | Decision | Reason |
|---|---|---|
| 21 | **Default S1 generator is `NVIDIA-Nemotron-3.5-Bolt-E4B-MLX-oQ4e`**; `OWLER_LLM_MODEL=Qwen3.6-35B-A3B-oQ4e-mtp` remains the higher-recall option | The maintainer asked for a lighter model; equal quality here at a quarter of the weights, and slightly faster |
| 25 | **`s1_cache.jsonl` now holds Nemotron answers only.** The 2B and Qwen entries were dropped because the extraction prompt and schema changed (cache keys include both) | Replays must match the current prompt; re-record a model with `OWLER_LLM_MODEL=<m> owler demo --live` then `owler --home .owler/demo cache export examples/software/s1_cache.jsonl` |
| 54 | **Thinking on oMLX needs `json_mode: free`**: under schema-constrained decoding the model produced 0 reasoning tokens. Thinking is not the default: `nemotron_think` is an optional engine in `profiles/m4-omlx.yaml`. The `chat_template_kwargs` setting itself is product decision 54 | Golden set, Nemotron, same MLX categorizer, one run: thinking off vs on: S1 precision 0.944 vs 0.943, recall 0.810 vs **0.794** (fails the 0.80 floor), CQs 21 vs 20/25, negatives accepted 0/20 both, S1 time about 4-5 min vs **12.8 min**. Wrong candidates reaching the categorizer: 14 vs **4**, so the extractor itself is cleaner; the categorizer already removed those on clean prose. Not confirmed here; judge on the real-data set (roadmap step 2), where extractor errors were the problem |
| 61 | **Default profile: Nemotron (thinking off) extracts, Qwen discovers; Spark-X2.6-4B and Qwen-as-extractor stay optional engines (maintainer's direction, 2026-11-13).** `profiles/m4-omlx.yaml` adds engines `spark` (schema JSON, `enable_thinking: false`; its template thinks by default), `spark_low` and `spark_high` (`reasoning_effort` low/high, free JSON). The engine fix found on the way (an empty `content` is a bad output, not a crash) is product decision 61 | **Golden set** (4-bit MLX categorizer, live): Spark thinking off S1 precision **1.00**, recall **0.825**, CQs 21/25, 7.4 min, vs Nemotron 0.944 / 0.810, 21/25, about 4-5 min. Spark with thinking was dropped: bf16 weights generate about 13 tokens/s on oMLX and one `low` call spent its 16k-token budget thinking (about 20 min) with no answer. **Real-data design docs** (4 docs, labelled blind pool of 396 facts, aggregate counts only): Spark proposed 25 candidates in 138 calls (Nemotron 231, Qwen 151-156), accepted 13, 4 correct: pooled recall 0.04 (free JSON mode: 26 accepted, 5 correct). It answers short ADR prose well and long mixed docs (tables, lists, plans) mostly with an empty list. **Qwen is not deterministic on oMLX at temperature 0** (the `-mtp` build): four runs with byte-identical prompts gave identical answers on 134 of 138 chunks; one chunk gave 30 `partOf` facts in two runs and none in the other two, which alone moves Qwen from precision/recall 0.46-0.49 / 0.40-0.45 to 0.26-0.28 / 0.17-0.19 (Nemotron, one run: 0.28 / 0.33). Phased runs (decision 53) took 5-7 min with 0 generator calls in pass B. Conclusions: the golden set's short one-fact sentences do not predict real-doc yield; on 4 docs, run noise is as large as the gaps between models, so the extractor choice waits for a bigger labelled set (roadmap step 2), and live comparisons are repeated before they are trusted. Recorded answers keep any one run reproducible |

## Memory and phased runs

| # | Decision | Reason |
|---|---|---|
| 41 | **Memory is measured with `footprint`, not RSS: `scripts/measure_memory.py -- <command>`.** It samples the model server, the command's process tree and `vm_stat` and prints peaks and means. First result (`demo --live`, Nemotron + embeddinggemma in oMLX, Decision-2.0-Sol-2B on MPS): oMLX 9.0 GB peak, Owler 13.3 GB peak, stack about 22 GB; `ps` showed 0.9 GB for oMLX | RSS misses MLX/MPS weights (IOAccelerator: 6.1 of oMLX's 7.4 GB at rest). The 13.3 GB peak comes from the categorizer in float32; halving it is an open item because a dtype change can move the probabilities |
| 53 | **Phased runs when the generator and the categorizer do not fit together: `scripts/phased-ingest.sh` (machine tooling, not engine).** Pass A: scratch store, no categorizer, the generator fills the S1 cache; `cache export`; unload the generator (oMLX `POST /admin/api/models/<id>/unload`). Pass B: start the categorizer, `cache import` into the real store, ingest: S1 replays, categorizer and embeddings run live; the script fails if pass B makes any S1 call. No engine change: S1 answers depend only on (model, prompt, schema, chunk text), never on the store | Golden set, Qwen3.6-35B as S1 + MLX categorizer server: pass B replayed 72/72 S1 answers with 0 generator calls; system wired peak 25.0 GB of 36 (oMLX 22.5 GB with Qwen loaded; the categorizer server peaked at 6.4 GB under load). Quality vs Nemotron (same categorizer): S1 precision 0.944 -> **0.981**, recall 0.810 -> 0.810, categorizer AUC 0.888 -> 0.946, negatives accepted 0/20 both, CQs 21 -> 20/25 (cq22 lost: `Review queue dependsOn Write lock` not found). Every floor passes. 133 s end to end vs 16 s replayed Nemotron |
