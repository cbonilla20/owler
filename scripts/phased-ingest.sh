#!/usr/bin/env bash
# Phased ingest for machines that cannot hold the S1 generator and the categorizer at the same time.
# Machine tooling, not part of the engine: it only drives `owler` commands and the model servers (oMLX + the MLX
# categorizer runner). The engine already lets the two stages meet through the cache: S1 answers depend only on
# (model, prompt, schema, chunk text), never on the store, so they move from a scratch store to the real one.
#
#   Pass A  generator only   scratch store (hash embeddings, no categorizer): S1 answers go to the cache
#           unload the generator from oMLX
#   Pass B  categorizer only start the categorizer, import the cache into the real store, ingest: S1 replays,
#           categorizer and embeddings run live. Fails if any S1 call was made (a cache miss would reload the model)
#
#   scripts/phased-ingest.sh <home> <plan file>
#
# <home>: an initialized store (`owler --home <home> init --domain ...`). Plan file: one ingest per line,
# "<path> <kind> [more ingest options]"; blank lines and # comments are ignored. The models profile decides the
# generator and categorizer (OWLER_LLM_MODEL overrides the generator for both passes).
# Environment: OMLX_URL (default http://localhost:8999), CATEGORIZER_DIR (model folder for
# scripts/serve-categorizer-mlx.sh), CATEGORIZER_PORT (default 8000), OWLER (default "uv run owler").
set -euo pipefail
set -f                       # plan lines carry globs for owler (--glob *.md), not for the shell
HOME_DIR="${1:?usage: $0 <home> <plan file>}"
PLAN="${2:?usage: $0 <home> <plan file>}"
OMLX_URL="${OMLX_URL:-http://localhost:8999}"
CATEGORIZER_DIR="${CATEGORIZER_DIR:-$HOME/.omlx/models/moritalous/Decision-2.0-Sol-2B-MLX-4bit}"
CATEGORIZER_PORT="${CATEGORIZER_PORT:-8000}"
OWLER="${OWLER:-uv run owler}"
HERE="$(cd "$(dirname "$0")" && pwd)"
WORK="$(mktemp -d)"
CAT_PID=""
unload() { curl -s -m 60 -X POST -H "Authorization: Bearer ${KEY:-}" "$OMLX_URL/admin/api/models/$S1_MODEL/unload" >/dev/null 2>&1 || true; }
cleanup() { [ -n "$CAT_PID" ] && kill "$CAT_PID" 2>/dev/null; [ -n "${S1_MODEL:-}" ] && unload; true; }
trap cleanup EXIT
log() { echo "[phased $(date +%H:%M:%S)] $*" >&2; }

KEY="${OWLER_LLM_KEY:-$(grep -E '^OWLER_LLM_KEY=' .env 2>/dev/null | cut -d= -f2- || true)}"
S1_MODEL="$($OWLER --json --home "$HOME_DIR" doctor 2>/dev/null | python3 -c '
import json, re, sys
for c in json.load(sys.stdin)["checks"]:
    if c["check"] == "model_roles":
        m = re.search(r"s1_extractor=(\S+)", c["detail"]); print(m.group(1) if m else "")')"
S1_MODEL="${OWLER_LLM_MODEL:-$S1_MODEL}"
[ -n "$S1_MODEL" ] && [ "$S1_MODEL" != "none" ] || { log "no s1_extractor in the models profile"; exit 1; }
DOMAIN="$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["domain"])' "$HOME_DIR/config.json")"
lsof -iTCP:"$CATEGORIZER_PORT" -sTCP:LISTEN >/dev/null 2>&1 && { log "port $CATEGORIZER_PORT busy: stop the categorizer first"; exit 1; }

plan() { grep -vE '^\s*(#|$)' "$PLAN"; }

log "pass A: $S1_MODEL extracts into a scratch store ($WORK/scratch)"
$OWLER --home "$WORK/scratch" init --domain "$DOMAIN" --embed-provider hash --embed-dim 256 --decision-model none >/dev/null
plan | while read -r path kind rest; do
  # shellcheck disable=SC2086
  $OWLER --json --home "$WORK/scratch" ingest "$path" --kind "$kind" --no-decision $rest > "$WORK/a.json"
  python3 -c 'import json,sys; d=json.load(open(sys.argv[1])); c, h = d["llm_calls"], d["llm_cache_hits"]; print(f"  {sys.argv[2]}: {c} S1 calls, {h} cached", file=sys.stderr)' "$WORK/a.json" "$path"
done
$OWLER --json --home "$WORK/scratch" cache export "$WORK/s1.jsonl" >/dev/null

log "unloading $S1_MODEL from oMLX"
unload

log "pass B: categorizer up (port $CATEGORIZER_PORT)"
"$HERE/serve-categorizer-mlx.sh" "$CATEGORIZER_DIR" "$CATEGORIZER_PORT" > "$WORK/categorizer.log" 2>&1 &
CAT_PID=$!
for _ in $(seq 1 180); do curl -s -m 2 "http://127.0.0.1:$CATEGORIZER_PORT/health" >/dev/null 2>&1 && break; sleep 1; done
curl -s -m 2 "http://127.0.0.1:$CATEGORIZER_PORT/health" >&2 || { log "categorizer did not start; see $WORK/categorizer.log"; exit 1; }
echo >&2
$OWLER --json --home "$HOME_DIR" cache import "$WORK/s1.jsonl" >/dev/null
plan | while read -r path kind rest; do
  # shellcheck disable=SC2086
  $OWLER --json --home "$HOME_DIR" ingest "$path" --kind "$kind" $rest > "$WORK/b.json"
  python3 -c '
import json, sys
d = json.load(open(sys.argv[1]))
c, h = d["llm_calls"], d["llm_cache_hits"]
print(f"  {sys.argv[2]}: {c} S1 calls (must be 0), {h} replayed", file=sys.stderr)
sys.exit(1 if d["llm_calls"] else 0)' "$WORK/b.json" "$path" || { log "pass B called the generator: cache keys differ between passes"; exit 1; }
done
log "done; store: $HOME_DIR (work files: $WORK)"
