"""`owler categorizer status|setup|stop` (decisions 82, 104): the categorizer is optional; this prepares one for the machine at hand.

Owler works without a categorizer (kind `none`: S1 facts are checked by quote, modality and the gate only). A user
who wants the support and triage checks runs `owler categorizer setup`. It does something only when nothing usable
is set: when the profile's categorizer answers, it reports that and stops. Otherwise it picks a **backend** for the
operating system and hardware (or takes `--backend` / `--url`):

| Backend | Where | Model | Server |
|---|---|---|---|
| `mlx` | macOS on Apple Silicon | `moritalous/Decision-2.0-Sol-2B-MLX-4bit` (4-bit, ~1 GB) | `categorizer_server_mlx.py` (this package; runs the folder's `MLXDecision`) |
| `torch` | Linux, Windows, Intel macOS (and Apple Silicon on request) | `vllm-sr/Decision-2.0-Sol-2B` (original, ~4 GB) | `categorizer_server.py` (this package) |
| `remote` | anywhere | whatever the server runs | an existing System One server: a GPU box, a container, a cluster |

For `mlx` and `torch` it then

1. finds the model folder (`--model-dir`, an oMLX copy for MLX, or Owler's data folder) or downloads it with
   `uvx hf download`;
2. starts the server in a throwaway uv environment (Owler's own environment stays free of torch and mlx), in the
   background, on a loopback port, logging to `<config dir>/categorizer.log`. `torch` picks CUDA (NVIDIA, or AMD
   ROCm torch builds), then Apple MPS, then CPU; `--device` forces one, `--torch-index` points uv at a PyTorch wheel
   index (for example a CUDA build on Windows or a ROCm build on Linux). The model folder's Python runs, so this
   only happens with `--trust-remote-code`. The `mlx` server enforces a memory policy (bounded MLX cache, cache
   cleared after each request, a memory budget it exits over) and exits after `--idle-timeout` seconds without a
   request (decision 107); `setup` starts it again;
3. binds it in the models profile (engine `categorizer_local`, kind `http_systemone`, the thresholds measured for
   that model), after saving the profile as `models.yaml.bak`. With no profile yet, it writes one from the shipped
   `claude-agent` profile.

`--url` skips 1 and 2: it checks the server's `/health` and binds it. In-process kinds (`transformers_classifier`,
`mlx_classifier`) stay available by hand for users who want no server at all.
"""

from __future__ import annotations

import os
import platform
import shutil
import signal
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlparse

import httpx
import yaml

from . import paths
from .roles import find_models_file, load_models

ENGINE = "categorizer_local"


@dataclass(frozen=True)
class Backend:
    name: str
    repo: str                      # Hugging Face id to download
    marker: str                    # a file that proves a folder holds this model
    deps: tuple[str, ...]          # the throwaway environment of the server
    thresholds: dict               # measured for this model build


MLX = Backend("mlx", "moritalous/Decision-2.0-Sol-2B-MLX-4bit", "mlx_decision.py",
              ("mlx>=0.32.3", "mlx-lm>=0.32.0", "torch>=2.15.0", "transformers>=5.17", "safetensors", "numpy",
               "huggingface_hub"),
              {"support_min": 0.5, "triage_min": 0.65})             # 4-bit conversion
TORCH = Backend("torch", "vllm-sr/Decision-2.0-Sol-2B", "modeling_decision2.py",
                ("torch", "transformers>=5.17", "safetensors"),
                {"support_min": 0.5, "triage_min": 0.70})            # original float32 model
BACKENDS = {"mlx": MLX, "torch": TORCH}
REPO = MLX.repo                    # kept for callers of the first version
THRESHOLDS = MLX.thresholds


def data_dir() -> Path:
    base = os.environ.get("XDG_DATA_HOME") or os.environ.get("LOCALAPPDATA") or str(Path.home() / ".local" / "share")
    return Path(base).expanduser() / "owler"


def state_files() -> tuple[Path, Path]:
    d = paths.config_dir()
    return d / "categorizer.pid", d / "categorizer.log"


def apple_silicon() -> bool:
    return sys.platform == "darwin" and platform.machine() == "arm64"


def gpu() -> str | None:
    """The accelerator a torch server can use, found without importing torch: cuda, rocm, mps or None."""
    if shutil.which("nvidia-smi"):
        try:
            if subprocess.run(["nvidia-smi", "-L"], capture_output=True, timeout=10, check=False).returncode == 0:
                return "cuda"
        except (OSError, subprocess.SubprocessError):
            pass
    if shutil.which("rocm-smi") or Path("/opt/rocm").is_dir():
        return "rocm"
    if apple_silicon():
        return "mps"
    return None


def detect() -> dict:
    """This machine and the backend `setup` would pick for it."""
    acc = gpu()
    backend = "mlx" if apple_silicon() else "torch"
    out = {"os": sys.platform, "machine": platform.machine(), "accelerator": acc or "cpu", "backend": backend,
           "model": BACKENDS[backend].repo}
    if backend == "torch":
        if acc == "rocm":
            out["hint"] = ("AMD GPU: pass --torch-index with a ROCm wheel index from pytorch.org, or the server "
                           "falls back to CPU")
        elif acc == "cuda" and sys.platform == "win32":
            out["hint"] = ("Windows: PyPI torch is CPU-only; pass --torch-index with a CUDA wheel index from "
                           "pytorch.org to use the GPU")
        elif acc is None:
            out["hint"] = "no GPU found: the original model runs on CPU (slower; fine for small batches)"
    return out


def health(base_url: str, timeout: float = 3.0, key: str | None = None) -> dict | None:
    """The server's /health answer, or None. `base_url` ends in /v1, like the profile's."""
    root = base_url.rstrip("/").removesuffix("/v1")
    headers = {"Authorization": f"Bearer {key}"} if key else {}
    try:
        r = httpx.get(f"{root}/health", timeout=timeout, headers=headers)
        return r.json() if r.status_code == 200 else None
    except (httpx.HTTPError, ValueError):
        return None


def alive(pid: int) -> bool:
    if pid <= 0:
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except OSError:                    # exists, owned by someone else (or Windows quirks): treat as alive
        return True
    return True


def status() -> dict:
    """What the models profile binds as categorizer, whether it answers, and what this machine would use."""
    f = find_models_file()
    prof = load_models(f) if f else None
    spec = prof.engine("categorizer") if prof else None
    out = {"profile": str(f) if f else None, "engine": prof.roles.get("categorizer") if prof else None,
           "kind": spec.kind if spec else None, "base_url": spec.base_url if spec else None,
           "model": spec.model if spec else None}
    if spec is None or spec.kind == "none":
        out["state"] = "not configured"
    elif spec.kind == "http_systemone":
        h = health(spec.base_url)
        out["state"] = "running" if h else "unreachable"
        if h and spec.model and h.get("model") != spec.model:
            out["state"] = f"running, but it reports model {h.get('model')!r}"
        if h and h.get("device"):
            out["device"] = h["device"]
    else:
        out["state"] = f"in-process ({spec.kind}): loads on first use"
    pid_file, log = state_files()
    if pid_file.exists():
        pid = int(pid_file.read_text().strip() or 0)
        if alive(pid):
            out["started_by_owler"] = {"pid": pid, "log": str(log)}
        else:                                                          # exited (idle timeout, budget, crash)
            pid_file.unlink(missing_ok=True)
            out["last_log"] = str(log)
    out["this_machine"] = detect()
    return out


def find_model_dir(given: Path | None, backend: Backend = MLX) -> Path | None:
    cands = [given] if given else [data_dir() / "models" / backend.repo]
    if not given and backend is MLX:
        cands.insert(0, Path.home() / ".omlx" / "models" / backend.repo)
    return next((p.expanduser() for p in cands if p and (p.expanduser() / backend.marker).is_file()), None)


def download(dest: Path, backend: Backend = MLX) -> None:
    uvx = shutil.which("uvx")
    if not uvx:
        raise RuntimeError("uvx not found: install uv (https://docs.astral.sh/uv/) or pass --model-dir")
    dest.mkdir(parents=True, exist_ok=True)
    subprocess.run([uvx, "--from", "huggingface_hub", "hf", "download", backend.repo, "--local-dir", str(dest)],
                   check=True)
    if not (dest / backend.marker).is_file():
        raise RuntimeError(f"{backend.repo} downloaded to {dest} but has no {backend.marker}")


IDLE_TIMEOUT = 1800                # seconds without a request before the mlx server exits
MAX_MEMORY_GB = 8.0                # the mlx server's memory budget (active + cache)


def runner_command(model_dir: Path, port: int, backend: Backend = MLX, device: str = "auto",
                   torch_index: str | None = None, idle_timeout: int = IDLE_TIMEOUT,
                   max_memory_gb: float = MAX_MEMORY_GB) -> list[str]:
    uv = shutil.which("uv")
    if not uv:
        raise RuntimeError("uv not found: install it from https://docs.astral.sh/uv/")
    argv = [uv, "run", "--isolated", "--no-project", "--python", "3.12"]
    if torch_index:
        argv += ["--index", torch_index]
    for d in backend.deps:
        argv += ["--with", d]
    if backend is MLX:                 # never the folder's own server: it has no memory or lifetime policy
        server = Path(__file__).with_name("categorizer_server_mlx.py")
        return argv + ["python", "-I", str(server), "--model-dir", str(model_dir), "--host", "127.0.0.1",
                       "--port", str(port), "--idle-timeout", str(idle_timeout), "--max-memory-gb", str(max_memory_gb)]
    server = Path(__file__).with_name("categorizer_server.py")
    return argv + ["python", "-I", str(server), "--model-dir", str(model_dir), "--device", device,
                   "--host", "127.0.0.1", "--port", str(port), "--name", backend.repo.split("/")[-1]]


def start(model_dir: Path, port: int, wait: float = 600.0, backend: Backend = MLX, device: str = "auto",
          torch_index: str | None = None, idle_timeout: int = IDLE_TIMEOUT,
          max_memory_gb: float = MAX_MEMORY_GB) -> dict:
    """Start the server in the background and wait for /health. The first start also builds its environment."""
    pid_file, log = state_files()
    log.parent.mkdir(parents=True, exist_ok=True)
    work = Path(os.environ.get("TMPDIR") or os.environ.get("TEMP") or "/tmp") / "owler-categorizer"
    work.mkdir(parents=True, exist_ok=True)                            # never a folder with stray .py files
    env = {**os.environ, "HF_HUB_OFFLINE": "1"}
    detach = ({"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP} if sys.platform == "win32"
              else {"start_new_session": True})
    with log.open("ab") as out:
        p = subprocess.Popen(runner_command(model_dir, port, backend, device, torch_index, idle_timeout,
                                            max_memory_gb), cwd=work, env=env,
                             stdout=out, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, **detach)
    pid_file.write_text(str(p.pid))
    url = f"http://127.0.0.1:{port}/v1"
    t0 = time.monotonic()
    while time.monotonic() - t0 < wait:
        h = health(url, timeout=2)
        if h:
            return {"pid": p.pid, "base_url": url, "model": h.get("model"), "device": h.get("device"),
                    "log": str(log), "seconds": round(time.monotonic() - t0, 1)}
        if p.poll() is not None:
            raise RuntimeError(f"the categorizer server exited with {p.returncode}; see {log}")
        time.sleep(2)
    raise RuntimeError(f"the categorizer server did not answer on {url} within {wait:.0f}s; see {log}")


def stop() -> dict:
    pid_file, _ = state_files()
    if not pid_file.exists():
        return {"stopped": None, "note": "no categorizer started by owler"}
    pid = int(pid_file.read_text().strip() or 0)
    try:
        if sys.platform == "win32":
            os.kill(pid, signal.CTRL_BREAK_EVENT)
        else:
            os.killpg(pid, signal.SIGTERM)
    except (ProcessLookupError, OSError):
        pass
    pid_file.unlink(missing_ok=True)
    return {"stopped": pid}


def bind(base_url: str, model: str, thresholds: dict | None = None, api_key_env: str | None = None) -> dict:
    """Bind a System One server as the profile's categorizer. Returns where and what changed."""
    f = find_models_file()
    if f is None:
        f = paths.config_dir() / "models.yaml"
        f.parent.mkdir(parents=True, exist_ok=True)
        raw = yaml.safe_load((paths.profiles_dir() / "claude-agent.yaml").read_text())
        backup = None
    else:
        raw = yaml.safe_load(f.read_text())
        backup = f.with_name(f.name + ".bak")
        shutil.copyfile(f, backup)
    eng = {"kind": "http_systemone", "base_url": base_url, "model": model,
           "thresholds": dict(thresholds or THRESHOLDS)}
    if api_key_env:
        eng["api_key_env"] = api_key_env
    raw.setdefault("engines", {})[ENGINE] = eng
    raw.setdefault("roles", {})["categorizer"] = ENGINE
    head = ("# Models profile. `owler categorizer setup` bound the categorizer here; the previous file "
            f"is {backup.name if backup else 'none (written from profiles/claude-agent.yaml)'}.\n")
    f.write_text(head + yaml.safe_dump(raw, sort_keys=False, allow_unicode=True))
    load_models(f)                                                     # still valid
    return {"profile": str(f), "backup": str(backup) if backup else None, "engine": ENGINE}


def thresholds_for(model: str | None) -> dict:
    """Thresholds for a model name a server reports: the 4-bit build's for MLX, the original's otherwise."""
    return dict(MLX.thresholds if model and "mlx" in model.lower() else TORCH.thresholds)


def setup(model_dir: Path | None = None, port: int = 8000, trust_remote_code: bool = False,
          download_ok: bool = True, write_profile: bool = True, backend: str = "auto", device: str = "auto",
          url: str | None = None, torch_index: str | None = None, api_key_env: str | None = None,
          idle_timeout: int = IDLE_TIMEOUT, max_memory_gb: float = MAX_MEMORY_GB) -> dict:
    st = status()
    if st["state"] == "running" or st["state"].startswith("in-process"):
        return {"action": "none", "reason": "a categorizer is already set", **st}

    if url:                                                            # an existing server: check it, bind it
        key = os.environ.get(api_key_env) if api_key_env else None
        h = health(url, key=key)
        if not h or not h.get("model"):
            raise RuntimeError(f"no System One server answers on {url} (GET /health with a model name)")
        out = {"action": "bound", "backend": "remote", "base_url": url, "model": h["model"], "device": h.get("device")}
        if write_profile:
            out["bound"] = bind(url, h["model"], thresholds_for(h["model"]), api_key_env)
        return out

    name = ("mlx" if apple_silicon() else "torch") if backend == "auto" else backend
    if name not in BACKENDS:
        raise ValueError(f"unknown backend {backend!r}; use auto, mlx or torch (or --url for an existing server)")
    b = BACKENDS[name]
    if b is MLX and not apple_silicon():
        raise RuntimeError("the mlx backend needs macOS on Apple Silicon; use --backend torch here (CUDA, ROCm or "
                           "CPU), --url for a server elsewhere, or keep kind none")
    if st["state"] == "unreachable" and st["base_url"]:
        u = urlparse(st["base_url"])
        if u.hostname in ("localhost", "127.0.0.1") and u.port:
            port = u.port                                              # start it where the profile already points
    folder = find_model_dir(model_dir, b)
    downloaded = False
    if folder is None:
        if model_dir or not download_ok:
            raise FileNotFoundError(f"no {b.marker} in {model_dir or 'the known folders'}; drop --no-download "
                                    f"to fetch {b.repo}")
        folder = data_dir() / "models" / b.repo
        download(folder, b)
        downloaded = True
    if not trust_remote_code:
        py = sorted(str(p.relative_to(folder)) for p in folder.rglob("*.py") if "__pycache__" not in p.parts)
        raise PermissionError(f"the {b.name} server executes Python from {folder} ({', '.join(py[:12])}"
                              f"{', …' if len(py) > 12 else ''}). Read it, then rerun with --trust-remote-code")
    run = start(folder, port, backend=b, device=device, torch_index=torch_index, idle_timeout=idle_timeout,
                max_memory_gb=max_memory_gb)
    out = {"action": "started", "backend": b.name, "model_dir": str(folder), "downloaded": downloaded, **run}
    already = st["state"] == "unreachable" and st["model"] == run["model"]   # the profile points here already
    if write_profile and not already:
        out["bound"] = bind(run["base_url"], run["model"], b.thresholds)
    return out
