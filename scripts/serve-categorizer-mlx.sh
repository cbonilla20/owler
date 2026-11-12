#!/usr/bin/env bash
# Serve a Decision-2.0 MLX conversion as a System One endpoint (Apple Silicon only).
# Uses the mlx_decision.py runner shipped in the model folder, in a throwaway environment: Owler's own environment
# stays free of torch/mlx. Read the folder's Python before the first run (it is executed).
#
#   scripts/serve-categorizer-mlx.sh ~/.omlx/models/moritalous/Decision-2.0-Sol-2B-MLX-4bit [port]
#
# Then bind it in the models profile: kind http_systemone, base_url http://localhost:<port>/v1,
# model = the name GET /health reports.
set -euo pipefail
MODEL_DIR="${1:?usage: $0 <model folder> [port]}"
PORT="${2:-8000}"
[ -f "$MODEL_DIR/mlx_decision.py" ] || { echo "no mlx_decision.py in $MODEL_DIR" >&2; exit 1; }
cd "$(mktemp -d)"            # never run from a folder with stray .py files
HF_HUB_OFFLINE=1 exec uv run --isolated --no-project --python 3.12 \
  --with "mlx>=0.32.3" --with "mlx-lm>=0.32.0" --with "torch>=2.15.0" --with "transformers>=5.17" \
  --with safetensors --with numpy --with huggingface_hub --with fastapi --with uvicorn \
  python "$MODEL_DIR/mlx_decision.py" --host 127.0.0.1 --port "$PORT"
