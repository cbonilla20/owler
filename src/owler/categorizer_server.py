"""A System One server for the original Decision-2.0 model (transformers + torch), any OS.

`owler categorizer setup --backend torch` runs this file in a throwaway uv environment (torch, transformers,
safetensors), so Owler's own environment never needs torch. It is standalone on purpose: standard library plus
torch and transformers only, no import from the `owler` package, and it is started with `python -I` so the folder
it lives in is not on `sys.path`.

    python -I categorizer_server.py --model-dir DIR [--device auto|cuda|mps|cpu] [--host 127.0.0.1] [--port 8000]

API (the same as the MLX runner, kind `http_systemone`):
    GET  /health                        -> {"status": "ok", "model": NAME, "device": DEVICE}
    POST /systemone {model, state, questions} -> {"model": NAME, "answers": {...}}

The model folder's Python is executed (`trust_remote_code=True`); `owler categorizer setup` only starts this after
`--trust-remote-code`. Requests are served one at a time: the model is not shared between threads.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path


def pick_device(want: str) -> str:
    import torch

    if want != "auto":
        return want
    if torch.cuda.is_available():                 # NVIDIA CUDA, and AMD ROCm builds of torch report here too
        return "cuda"
    mps = getattr(torch.backends, "mps", None)
    if mps is not None and mps.is_available():
        return "mps"
    return "cpu"


def load(model_dir: Path, device: str):
    os.environ.setdefault("TRANSFORMERS_VERBOSITY", "error")
    os.environ.setdefault("HF_HUB_DISABLE_PROGRESS_BARS", "1")
    from transformers import AutoModel

    model = AutoModel.from_pretrained(str(model_dir), trust_remote_code=True)
    dev = pick_device(device)
    if dev != "cpu":
        try:
            model = model.to(dev)
        except Exception as e:  # noqa: BLE001 - device back-ends raise many types; fall back to cpu loudly
            print(f"could not move the model to {dev} ({type(e).__name__}: {e}); using cpu", file=sys.stderr)
            dev = "cpu"
    return model, dev


def make_handler(model, name: str, device: str):
    class Handler(BaseHTTPRequestHandler):
        def _send(self, code: int, body: dict) -> None:
            data = json.dumps(body).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            if self.path.rstrip("/") in ("/health", "/v1/health"):
                self._send(200, {"status": "ok", "model": name, "device": device})
            else:
                self._send(404, {"error": "not found"})

        def do_POST(self):
            if self.path.rstrip("/") not in ("/systemone", "/v1/systemone"):
                self._send(404, {"error": "not found"})
                return
            try:
                req = json.loads(self.rfile.read(int(self.headers.get("Content-Length", "0") or 0)) or b"{}")
                if req.get("model") not in (None, name):
                    self._send(400, {"error": f"this server runs {name!r}, not {req.get('model')!r}", "model": name})
                    return
                out = model.system_one(state=req["state"], questions=req["questions"])
                self._send(200, {"model": name, "answers": out["answers"]})
            except Exception as e:  # noqa: BLE001 - HTTP boundary: report, keep serving
                self._send(500, {"error": f"{type(e).__name__}: {e}", "model": name})

        def log_message(self, fmt, *args):  # one line per request on stderr (the setup log)
            sys.stderr.write("%s %s\n" % (self.address_string(), fmt % args))

    return Handler


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--model-dir", required=True, type=Path)
    ap.add_argument("--device", default="auto", choices=["auto", "cuda", "mps", "cpu"])
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8000)
    ap.add_argument("--name", default=None, help="Model name reported to clients (default: the folder name)")
    a = ap.parse_args(argv)
    model, dev = load(a.model_dir.expanduser(), a.device)
    name = a.name or a.model_dir.expanduser().resolve().name
    print(f"serving {name} on {dev} at http://{a.host}:{a.port}", file=sys.stderr, flush=True)
    HTTPServer((a.host, a.port), make_handler(model, name, dev)).serve_forever()


if __name__ == "__main__":
    main()
