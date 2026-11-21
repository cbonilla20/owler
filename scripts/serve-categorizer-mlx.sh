#!/usr/bin/env bash
# Serve a Decision-2.0 MLX conversion as a System One endpoint (Apple Silicon only).
# Runs Owler's categorizer_server_mlx.py (decision 107), which loads MLXDecision from the model folder's
# mlx_decision.py and enforces a memory and lifetime policy: bounded MLX cache, cache cleared after each request,
# a memory budget it exits over (code 75), and an idle timeout (exit 0). Never run the folder's own server
# (`python mlx_decision.py`): it has no such policy and grew to 27 GB over four days.
# The environment is throwaway: Owler's own stays free of torch/mlx. Read the folder's Python before the first run.
#
#   scripts/serve-categorizer-mlx.sh ~/.omlx/models/moritalous/Decision-2.0-Sol-2B-MLX-4bit [port] [server flags]
#   e.g. ... 8000 --idle-timeout 600 --max-memory-gb 6
#
# Then bind it in the models profile: kind http_systemone, base_url http://localhost:<port>/v1,
# model = the name GET /health reports.
set -euo pipefail
MODEL_DIR="${1:?usage: $0 <model folder> [port] [server flags]}"
PORT="${2:-8000}"
shift $(( $# >= 2 ? 2 : 1 ))
[ -f "$MODEL_DIR/mlx_decision.py" ] || { echo "no mlx_decision.py in $MODEL_DIR" >&2; exit 1; }
SERVER="$(cd "$(dirname "$0")/.." && pwd)/src/owler/categorizer_server_mlx.py"
cd "$(mktemp -d)"            # never run from a folder with stray .py files
HF_HUB_OFFLINE=1 exec uv run --isolated --no-project --python 3.12 \
  --with "mlx>=0.32.3" --with "mlx-lm>=0.32.0" --with "torch>=2.15.0" --with "transformers>=5.17" \
  --with safetensors --with numpy --with huggingface_hub \
  python -I "$SERVER" --model-dir "$MODEL_DIR" --host 127.0.0.1 --port "$PORT" "$@"
