"""A System One server for the 4-bit MLX Decision-2.0 conversion, with memory and lifetime policies (decision 107).

The model folder ships `mlx_decision.py`, whose `MLXDecision` class runs the model. Its own server
(`python mlx_decision.py`) has no memory or lifetime policy: MLX keeps freed Metal buffers in a cache whose limit
defaults to 1.5x the GPU working set (45 GB on a 36 GB M4 Max), every request has a new padded shape, and nothing
stops the process. One instance reached a 27 GB footprint after 4 days and 20 hours of uptime (2026-11-21). This
file replaces that server. It loads `MLXDecision` from the folder unchanged (a new download would overwrite any
edit) and enforces these policies:

| Policy | Default | Flag | Why |
|---|---|---|---|
| MLX buffer-cache limit | 0.5 GB | `--cache-limit-gb` | freed buffers are reclaimed above this, not kept |
| Cache cleared after each request | on | - | idle memory goes back to the model weights |
| Memory budget (active + cache) | 8 GB | `--max-memory-gb` | over it after a request: clear the cache; still over: exit 75 |
| Idle timeout | 1800 s | `--idle-timeout` | no request for this long: exit 0 (`owler categorizer setup` restarts it) |
| Questions per request | 256 | `--max-questions` | bounds one request's work |
| Request body | 4 MB | `--max-body-mb` | bounds one request's input |
| Padded tokens per backbone call | 16384 | `--batch-tokens` | bounds activation memory; answers do not change |

It is standalone, like `categorizer_server.py`: standard library plus mlx and the folder's dependencies, no import
from the `owler` package, started with `python -I`. Requests are served one at a time.

    python -I categorizer_server_mlx.py --model-dir DIR [--host 127.0.0.1] [--port 8000] [policy flags]

API (kind `http_systemone`, the same as the torch server):
    GET  /health                              -> {"status", "model", "device", "memory": {...}, "policy": {...}, ...}
    POST /systemone {model, state, questions} -> {"model", "answers", "usage", "latency_ms"}

`apply_memory_policy` and `release` are also used by the in-process `mlx_classifier` kind (owler.categorizer).
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
import sys
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

GB = 1024 ** 3
EXIT_OVER_BUDGET = 75          # EX_TEMPFAIL: the memory budget was exceeded; restart to recover


def apply_memory_policy(cache_limit_gb: float = 0.5, max_memory_gb: float = 8.0) -> None:
    """Bound the MLX buffer cache and set MLX's memory guideline. Call before loading the model."""
    import mlx.core as mx

    mx.set_cache_limit(int(cache_limit_gb * GB))
    mx.set_memory_limit(int(max_memory_gb * GB))


def release() -> None:
    """Return cached Metal buffers to the system (after a request)."""
    import mlx.core as mx

    mx.clear_cache()


def memory() -> dict:
    import mlx.core as mx

    return {"active_gb": round(mx.get_active_memory() / GB, 3), "cache_gb": round(mx.get_cache_memory() / GB, 3),
            "peak_gb": round(mx.get_peak_memory() / GB, 3)}


def load(model_dir: Path, batch_tokens: int):
    """`MLXDecision` from the folder's `mlx_decision.py`, local files only (no network)."""
    os.environ.setdefault("TRANSFORMERS_VERBOSITY", "error")
    os.environ["HF_HUB_OFFLINE"] = "1"
    os.environ["DECISION_BATCH_TOKENS"] = str(batch_tokens)
    spec = importlib.util.spec_from_file_location("owler_mlx_decision", model_dir / "mlx_decision.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod.MLXDecision(model_dir / "decision", model_dir)


def clean_question(q: dict) -> dict:
    """Accept requests the original runtime rejects (as `mlx_decision._clean` does): structured instructions become
    JSON text, empty choice descriptions fall back to the option id, incomplete yes/no criteria are dropped."""
    q = dict(q)
    if not isinstance(q.get("instructions"), str):
        q["instructions"] = json.dumps(q.get("instructions"), ensure_ascii=False)
    c = q.get("criteria")
    if q.get("type") == "choice" and isinstance(c, dict):
        q["criteria"] = {k: v or k for k, v in c.items()}
    if q.get("type") == "noul" and isinstance(c, dict):
        c = {k: v for k, v in c.items() if v}
        if set(c) == {"true", "false"}:
            q["criteria"] = c
        else:
            q.pop("criteria")
    return q


class Server(HTTPServer):
    """One request at a time. `run()` returns the exit code: 0 after `idle_timeout` seconds without a request,
    EXIT_OVER_BUDGET when memory stays over the budget after a request."""

    timeout = 1.0                                            # handle_request() wakes up at least this often

    def __init__(self, addr, handler, engine, name: str, policy: dict):
        super().__init__(addr, handler)
        self.engine, self.name, self.policy = engine, name, policy
        self.started = self.last_request = time.monotonic()
        self.requests = 0
        self.exit_code: int | None = None

    def run(self) -> int:
        while self.exit_code is None:
            self.handle_request()
            idle = time.monotonic() - self.last_request
            if self.exit_code is None and self.policy["idle_timeout_s"] and idle > self.policy["idle_timeout_s"]:
                log(f"idle for {idle:.0f}s (limit {self.policy['idle_timeout_s']}s): exiting")
                self.exit_code = 0
        return self.exit_code

    def enforce_budget(self) -> None:
        """After a request: clear the cache; when active + cache is still over the budget, exit."""
        release()
        m = memory()
        if m["active_gb"] + m["cache_gb"] > self.policy["max_memory_gb"]:
            log(f"memory {m} is over the {self.policy['max_memory_gb']} GB budget after clearing the cache: exiting")
            self.exit_code = EXIT_OVER_BUDGET


def log(msg: str) -> None:
    sys.stderr.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {msg}\n")
    sys.stderr.flush()


class Handler(BaseHTTPRequestHandler):
    server: Server

    def _send(self, code: int, body: dict) -> None:
        data = json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        s = self.server
        if self.path.rstrip("/") not in ("/health", "/v1/health"):
            self._send(404, {"error": "not found"})
            return
        now = time.monotonic()
        self._send(200, {"status": "ok", "model": s.name, "device": "mlx", "memory": memory(), "policy": s.policy,
                         "uptime_s": round(now - s.started), "idle_s": round(now - s.last_request),
                         "requests": s.requests})

    def do_POST(self):
        s = self.server
        if self.path.rstrip("/") not in ("/systemone", "/v1/systemone"):
            self._send(404, {"error": "not found"})
            return
        s.last_request = time.monotonic()
        size = int(self.headers.get("Content-Length", "0") or 0)
        if size > s.policy["max_body_mb"] * 1024 * 1024:
            self._send(413, {"error": f"request body {size} bytes is over {s.policy['max_body_mb']} MB", "model": s.name})
            return
        started = time.perf_counter()
        try:
            req = json.loads(self.rfile.read(size) or b"{}")
            if req.get("model") not in (None, s.name):
                self._send(400, {"error": f"this server runs {s.name!r}, not {req.get('model')!r}", "model": s.name})
                return
            questions = req["questions"]
            if not isinstance(questions, dict):
                raise TypeError("questions must be an object")
            if len(questions) > s.policy["max_questions"]:
                self._send(413, {"error": f"{len(questions)} questions is over {s.policy['max_questions']}",
                                 "model": s.name})
                return
            answers, tokens = s.engine.system_one(req["state"], {k: clean_question(v) for k, v in questions.items()})
        except (ValueError, KeyError, TypeError) as e:
            self._send(422, {"error": f"{type(e).__name__}: {e}", "model": s.name})
            return
        except Exception as e:  # noqa: BLE001 - HTTP boundary: report, keep serving (the budget check still runs)
            self._send(500, {"error": f"{type(e).__name__}: {e}", "model": s.name})
            return
        finally:
            s.requests += 1
            s.last_request = time.monotonic()
            s.enforce_budget()
        ms = round((time.perf_counter() - started) * 1000, 2)
        self._send(200, {"model": s.name, "answers": answers, "usage": {"input_tokens": tokens, "output_tokens": 0},
                         "latency_ms": ms})
        log(f"POST /systemone {len(questions)}q {tokens}tok {ms}ms memory={memory()}")

    def log_request(self, code="-", size="-"):  # successful requests are logged by do_POST, with memory
        if str(code).startswith(("4", "5")):
            log(f"{self.requestline!r} {code}")

    def log_message(self, fmt, *args):
        log("%s %s" % (self.address_string(), fmt % args))


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--model-dir", required=True, type=Path)
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8000)
    ap.add_argument("--cache-limit-gb", type=float, default=0.5)
    ap.add_argument("--max-memory-gb", type=float, default=8.0)
    ap.add_argument("--idle-timeout", type=int, default=1800, help="seconds without a request before exiting; 0 = never")
    ap.add_argument("--max-questions", type=int, default=256)
    ap.add_argument("--max-body-mb", type=float, default=4.0)
    ap.add_argument("--batch-tokens", type=int, default=16384)
    a = ap.parse_args(argv)
    if a.host not in ("127.0.0.1", "localhost", "::1"):
        log(f"warning: listening on {a.host}; this server has no authentication")
    policy = {"cache_limit_gb": a.cache_limit_gb, "max_memory_gb": a.max_memory_gb, "idle_timeout_s": a.idle_timeout,
              "max_questions": a.max_questions, "max_body_mb": a.max_body_mb, "batch_tokens": a.batch_tokens}
    apply_memory_policy(a.cache_limit_gb, a.max_memory_gb)
    model_dir = a.model_dir.expanduser().resolve()
    engine = load(model_dir, a.batch_tokens)
    release()
    httpd = Server((a.host, a.port), Handler, engine, engine.name, policy)
    log(f"serving {engine.name} (pid {os.getpid()}) at http://{a.host}:{a.port} policy={policy} memory={memory()}")
    try:
        return httpd.run()
    finally:
        httpd.server_close()


if __name__ == "__main__":
    sys.exit(main())
