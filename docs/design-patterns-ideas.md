Ollama is not part of the MVP but we can interprete here as an example of provider
### 1. NVIDIA Nemotron-3.5-Bolt-E4B on Apple Silicon

Testing **NVIDIA-Nemotron-3.5-Bolt-E4B (MLX oQ4e)** is a strategic move for Owler on an M4 Max:

  

- **Memory Headroom (~4 GB VRAM footprint):** Unlike the Qwen-35B checkpoint that consumed 18–20 GB (pushing your 36 GB unified pool close to macOS memory compression thresholds), Nemotron Bolt at 4-bit quant occupies only ~4 to 4.5 GB. This leaves >25 GB of free RAM for massive context windows, embedding batches, and OS buffers.
    
      
    
- **Tuned for Structured Output & Tooling:** Nemotron Bolt was explicitly trained via RLVR/RLHF on structured JSON extraction and agentic function calling. It is significantly less prone to JSON schema breakage than vanilla instruction models.
    
      
    
- **Direct MLX Integration:** Running natively via MLX avoids the Ollama HTTP/socket layer, reducing token latency and memory-copy overhead on Apple Silicon.
    
      
    
- **The Test to Watch:** Check its extraction on transitive properties and implicit relationships (like `affects` and `dependsOn`). If its ~4B active footprint matches Qwen-35B's recall on ADRs without hallucinating negated links, it becomes the ideal default extractor.
    
      
    

To prevent switching models from becoming a brittle mess of environment variables and hardcoded parse scripts, two core architecture patterns are needed: **Role-Decoupled Provider Configs** and a **Composable Output Pipeline**.

  

### 2. Configuration Pattern: Role-Decoupled Provider Factory

Never couple the task (`s1_extractor`, `s2_arbitrator`, `embedder`) directly to a specific model string. Use a **Registry + Factory Pattern** driven by a typed Pydantic configuration.

  

```
                  ┌───────────────────────────────┐
                  │      owler_config.yaml        │
                  │  (Declares roles & backends)  │
                  └───────────────┬───────────────┘
                                  │
                                  ▼
                   ┌─────────────────────────────┐
                   │        Config Loader        │
                   │ (Resolves roles to drivers) │
                   └──────┬───────────────┬──────┘
                          │               │
            role: "s1_extractor"     role: "embedder"
                          │               │
                          ▼               ▼
                   ┌─────────────┐ ┌─────────────┐
                   │ MLX Driver  │ │Ollama Driver│
                   │(Nemotron 4B)│ │  (BGE-M3)   │
                   └─────────────┘ └─────────────┘
```

#### A. The Configuration Schema (`config/models.yaml`)

YAML

```
version: "1.0"

# 1. Hardware & Runtime Defaults
runtime:
  device: "mps"                 # Apple Silicon Metal
  max_unified_memory_gb: 28.0   # Hard ceiling before warning

# 2. Declared Model Instances (Engines)
engines:
  nemotron_mlx:
    provider: "mlx"
    model_id: "mlx-community/NVIDIA-Nemotron-3.5-Bolt-E4B-MLX-oQ4e"
    context_window: 32768
    temperature: 0.0
    adapter_args:
      quantization: "oQ4e"

  qwen_moe:
    provider: "llama_cpp"
    model_path: "models/qwen3.6-35b-a3b-q4_k_m.gguf"
    context_window: 16384
    temperature: 0.0
    n_gpu_layers: -1

  bge_local:
    provider: "fastembed"        # or mlx-embeddings
    model_id: "BAAI/bge-m3"

  recorded_fixture:
    provider: "cache"
    cache_file: "fixtures/s1_cache.jsonl"

# 3. Role Bindings (Tasks point to engines, not strings)
roles:
  s1_extractor: "nemotron_mlx"
  s2_arbitrator: "qwen_moe"      # Loaded on-demand only
  embedder: "bge_local"
```

#### B. Unified Driver Protocol (`owler/providers/base.py`)

Every runtime driver implements a strict structural interface:

  

Python

```
from typing import Protocol, TypeVar, Type, Any
from pydantic import BaseModel

T = TypeVar("T", bound=BaseModel)

class InferenceProvider(Protocol):
    def generate_raw(self, prompt: str, stop: list[str] | None = None) -> str:
        """Raw generation fallback."""
        ...

    def generate_structured(self, prompt: str, schema: Type[T]) -> T:
        """Constrained generation directly yielding a validated Pydantic model."""
        ...
```

For MLX with Nemotron, the driver binds directly to Outlines or MLX-LM's regex/grammar logits processor to guarantee zero JSON syntax errors at generation time.

  

### 3. Output Handling Pattern: Typed Pipe-and-Filter

Raw LLM responses should not be directly committed to the database. They must flow through a **Chain of Responsibility** where each handler has one responsibility: sanitize, validate, ground, and route.

  

```
[Raw Generation Output]
          │
          ▼
┌─────────────────────────────────┐
│ 1. Text Sanitizer Filter        │  --> Strips markdown fences, trailing commas
└────────────────┬────────────────┘
                 ▼
┌─────────────────────────────────┐
│ 2. Schema Deserializer (Pydantic│  --> Validates fields, types, and required shapes
└────────────────┬────────────────┘
                 ▼
┌─────────────────────────────────┐
│ 3. Epistemic Modality Router    │  --> "negated" / "hypothetical" -> Sink: Observation
└────────────────┬────────────────┘
                 ▼
┌─────────────────────────────────┐
│ 4. Provenance Grounding Checker │  --> Verifies verbatim quote exists in chunk blob
└────────────────┬────────────────┘
                 ▼
┌─────────────────────────────────┐
│ 5. S2 Gate / Quarantine Router  │  --> To Delta-SHACL or proposals.jsonl
└─────────────────────────────────┘
```

#### A. The S1 Candidate Data Transfer Object (DTO)

The candidate contract captures extraction semantics and epistemic state:

  

Python

```
from typing import Literal
from pydantic import BaseModel, Field

class S1CandidateQuad(BaseModel):
    subject: str = Field(description="Normalized entity IRI or raw surface text")
    predicate: str = Field(description="Relation defined in schema.yaml")
    object: str = Field(description="Target entity or literal value")
    
    # Crucial epistemic field to prevent false positives
    modality: Literal["factual", "hypothetical", "counterfactual", "negated"] = "factual"
    
    quote: str = Field(description="Verbatim text snippet from source justifying triple")
    confidence_score: float = Field(default=1.0, ge=0.0, le=1.0)
```

#### B. The Composable Handlers (`owler/pipeline/handlers.py`)

Each handler inherits from a simple base class and can accept or divert candidates:

  

Python

```
from abc import ABC, abstractmethod
from typing import NamedTuple

class ExtractionContext(NamedTuple):
    source_chunk_text: str
    source_blob_sha: str
    active_schema: dict

class PipelineDecision(NamedTuple):
    is_valid: bool
    candidate: S1CandidateQuad | None
    quarantine_reason: str | None = None

class OutputFilter(ABC):
    @abstractmethod
    def process(self, cand: S1CandidateQuad, ctx: ExtractionContext) -> PipelineDecision:
        pass

# Filter 1: Epistemic & Modality Filter
class ModalityFilter(OutputFilter):
    def process(self, cand: S1CandidateQuad, ctx: ExtractionContext) -> PipelineDecision:
        if cand.modality in ("negated", "counterfactual", "hypothetical"):
            return PipelineDecision(
                is_valid=False,
                candidate=cand,
                quarantine_reason=f"Filtered out due to non-factual modality: {cand.modality}"
            )
        return PipelineDecision(is_valid=True, candidate=cand)

# Filter 2: Verbatim Provenance Checker (The Hallucination Killer)
class VerbatimGroundingFilter(OutputFilter):
    def process(self, cand: S1CandidateQuad, ctx: ExtractionContext) -> PipelineDecision:
        # Quote must exist inside the raw source chunk
        if cand.quote.strip() not in ctx.source_chunk_text:
            return PipelineDecision(
                is_valid=False,
                candidate=cand,
                quarantine_reason="Hallucination check failed: quote not found in source text"
            )
        return PipelineDecision(is_valid=True, candidate=cand)

# Filter 3: Invariant Sanity Filter
class InvariantFilter(OutputFilter):
    def process(self, cand: S1CandidateQuad, ctx: ExtractionContext) -> PipelineDecision:
        # Prevent self-loop absurdities
        if cand.subject.strip().lower() == cand.object.strip().lower():
            return PipelineDecision(
                is_valid=False,
                candidate=cand,
                quarantine_reason="Self-referential relation rejected"
            )
        return PipelineDecision(is_valid=True, candidate=cand)
```

#### C. The Orchestrator

Python

```
class S1OutputPipeline:
    def __init__(self, filters: list[OutputFilter]):
        self.filters = filters

    def process_candidates(
        self, 
        candidates: list[S1CandidateQuad], 
        ctx: ExtractionContext
    ) -> tuple[list[S1CandidateQuad], list[dict]]:
        accepted = []
        rejected = []

        for cand in candidates:
            passed = True
            for f in self.filters:
                decision = f.process(cand, ctx)
                if not decision.is_valid:
                    rejected.append({
                        "candidate": cand.model_dump(),
                        "reason": decision.quarantine_reason,
                        "blob_sha": ctx.source_blob_sha
                    })
                    passed = False
                    break
            if passed:
                accepted.append(cand)

        return accepted, rejected
```

### 4. Summary of Benefits for Owler

1. **Hot-Swappable Models:** You can benchmark `nemotron_mlx` against `qwen_moe` simply by changing one line in `models.yaml`:
    
      
    
    YAML
    
    ```
    roles:
      s1_extractor: "nemotron_mlx" # or "qwen_moe"
    ```
    
2. **Immediate Resolution of ADR-12 Trap:** Because the candidate schema enforces `modality`, Nemotron extracts `"would have depended on... but will not be built"` as `modality: "counterfactual"`. The `ModalityFilter` intercepts it and dumps it directly into `proposals.jsonl` / `rejected_observations`, completely fixing the false-positive edge without touching your ontology schema.
    
      
    
3. **Deterministic Fail-Safes:** The `VerbatimGroundingFilter` ensures that even if a model produces a plausible triple, it is rejected the instant its supporting quote does not match the file bytes.

  
Without Ollama, Owler becomes a **100% in-process, zero-daemon native binary/package** running directly on Apple Silicon unified memory via `uv run`.

  

### 1. The Zero-Daemon In-Process Stack

Every layer executes inside the Python process space as native C/Rust/Metal extensions:

  

```
┌────────────────────────────────────────────────────────────────────────┐
│                        OWLER CLI / MCP PROCESS                         │
│                                                                        │
│  ┌──────────────────────────┐            ┌──────────────────────────┐  │
│  │    S1 Extractor / VLM    │            │        Embeddings        │  │
│  │   mlx-lm / mlx-vlm       │            │   mlx-embeddings /       │  │
│  │   (Nemotron-3.5-Bolt)    │            │   fastembed (CoreML)     │  │
│  └────────────┬─────────────┘            └────────────┬─────────────┘  │
│               │ (Native Metal Buffer)                 │                │
│               ▼                                       ▼                │
│  ┌──────────────────────────────────────────────────────────────────┐  │
│  │                      IN-PROCESS STORAGE PLANE                    │  │
│  │  • SQLite (WAL Mode) + sqlite-vec (Virtual C-Extension)          │  │
│  │  • Ephemeral rdflib / py-oxigraph (In-Memory Rust/Python Graph)  │  │
│  │  • FTS5 BM25 Inverted Index                                      │  │
│  └──────────────────────────────────────────────────────────────────┘  │
└────────────────────────────────────────────────────────────────────────┘
```

|**Task**|**Replaced (Ollama Daemon)**|**In-Process Native Alternative**|**Why It Wins on M4 Max**|
|---|---|---|---|
|**SLM Extraction**|`ollama run qwen...` (HTTP POST)|`mlx-lm` (`NVIDIA-Nemotron-3.5-Bolt-E4B-MLX-oQ4e`)|Native unified memory pointers; zero socket latency; fine-grained token-level logit steering.|
|**Embeddings**|`ollama embed nomic...`|`fastembed` (CoreML / ONNX) or `mlx-embeddings`|Runs directly in Python, returning NumPy arrays inserted straight into `sqlite-vec` via C-bindings.|
|**Audio (Transcripts)**|`whisper.cpp` (Subprocess/Server)|`mlx-whisper`|Pure Metal-accelerated transcription in-process.|
|**Document Vision**|External OCR engine|`docling` with local CoreML/MPS backend|Bounding boxes and layout trees parsed straight into memory.|

### 2. Native Constrained Decoding in MLX

Without Ollama's HTTP abstraction, you gain direct programmatic access to token logits. You enforce the Pydantic extraction schema at the model’s sampling level using **Outlines (MLX backend)** or **logit bias acceptors**:

  

Python

```
import mlx.core as mx
from mlx_lm import load, generate
import outlines
from pydantic import BaseModel, Field
from typing import Literal

class S1CandidateTriple(BaseModel):
    subject: str
    predicate: str
    object: str
    modality: Literal["factual", "hypothetical", "counterfactual", "negated"]
    quote: str

class MLXExtractor:
    def __init__(self, model_id: str):
        # Loads directly into unified memory via Metal
        self.model, self.tokenizer = load(model_id)
        # Wrap via outlines mlx backend for grammar-constrained decoding
        self.generator = outlines.generate.json(self.model, self.tokenizer, S1CandidateTriple)

    def extract(self, chunk_text: str, schema_prompt: str) -> S1CandidateTriple:
        prompt = f"{schema_prompt}\n\nSource:\n{chunk_text}\n\nJSON Output:"
        # Logits are masked during generation: 0% syntax failures, 0 retries
        return self.generator(prompt)
```

### 3. In-Process Provider Pattern (No Daemons)

Your configuration engine changes from defining HTTP endpoints to loading Python driver classes dynamically:

  

#### Configuration (`config/models.yaml`)

YAML

```
version: "1.0"

runtime:
  backend: "mlx"
  device: "metal"

engines:
  s1_extractor:
    driver: "owler.providers.mlx.MLXStructuredDriver"
    model_id: "mlx-community/NVIDIA-Nemotron-3.5-Bolt-E4B-MLX-oQ4e"
    max_tokens: 2048
    temperature: 0.0

  embedder:
    driver: "owler.providers.embeddings.FastEmbedDriver"
    model_id: "BAAI/bge-m3"
    batch_size: 64

  transcriber:
    driver: "owler.providers.audio.MLXWhisperDriver"
    model_id: "mlx-community/whisper-large-v3-turbo"
```

#### The In-Process Driver Registry (`owler/providers/factory.py`)

Python

```
import importlib
from typing import Protocol, Type, TypeVar
from pydantic import BaseModel

T = TypeVar("T", bound=BaseModel)

class StructuredDriver(Protocol):
    def extract_structured(self, prompt: str, schema: Type[T]) -> T: ...

class EmbedDriver(Protocol):
    def embed_batch(self, texts: list[str]) -> list[list[float]]: ...

class ProviderFactory:
    _instances: dict[str, object] = {}

    @classmethod
    def get_driver(cls, role_cfg: dict) -> object:
        driver_path = role_cfg["driver"]
        if driver_path not in cls._instances:
            module_name, class_name = driver_path.rsplit(".", 1)
            module = importlib.import_module(module_name)
            driver_class = getattr(module, class_name)
            # Instantiate singleton driver directly in memory
            cls._instances[driver_path] = driver_class(role_cfg)
        return cls._instances[driver_path]
```

### 4. Operational Gains for Owler

1. **Zero Setup & Instant Cold Boot:** No need to instruct users or CI to run `ollama serve`, wait for port 11434, or pull models via shell scripts. A single `uv run owler ingest <dir>` pulls the Hugging Face weights to the local cache and runs immediately.
    
      
    
2. **Deterministic Lifecycle & Memory Cleanup:** When an Owler batch command finishes, the entire process terminates. The 4 GB of VRAM used by Nemotron and the embedding buffers are instantly and completely released back to macOS. There is no daemon lingering in the background consuming 15 GB of inactive unified RAM.
    
      
    
3. **True Offline Independence:** Because all models, tokenizers, and vector extensions are self-contained Python wheels and cached weight directories, `owler doctor --offline` can assert that zero TCP sockets or network bindings are opened during runtime.