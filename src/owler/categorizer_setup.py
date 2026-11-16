"""`owler categorizer status|setup|stop` (decision 82): the categorizer is optional; this prepares a local one.

Owler works without a categorizer (kind `none`: S1 facts are checked by quote, modality and the gate only). A user
who wants the support and triage checks runs `owler categorizer setup`. It does something only when nothing usable
is set: when the profile's categorizer answers, it reports that and stops. Otherwise, on Apple Silicon, it

1. finds the Decision-2.0 4-bit MLX model folder (`--model-dir`, an oMLX copy under `~/.omlx/models`, or Owler's
   own data folder), or downloads it from Hugging Face with `uvx hf download` (about 1 GB);
2. starts the folder's own runner (`mlx_decision.py`, a System One server) in a throwaway uv environment, in the
   background, on a loopback port, logging to `<config dir>/categorizer.log`. Owler's environment stays free of
   torch and mlx. The runner is Python shipped in the model folder: it only runs with `--trust-remote-code`;
3. binds it in the models profile (engine `categorizer_local`, kind `http_systemone`, the 4-bit thresholds of
   decision 73), after saving the profile as `models.yaml.bak`. With no profile yet, it writes one from the
   shipped `claude-agent` profile.

Other platforms: the in-process `transformers_classifier` kind (`owler[torch]`), set by hand; `setup` says so.
"""

from __future__ import annotations

import os
import platform
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

import httpx
import yaml

from . import paths
from .roles import find_models_file, load_models

REPO = "moritalous/Decision-2.0-Sol-2B-MLX-4bit"
ENGINE = "categorizer_local"
THRESHOLDS = {"support_min": 0.5, "triage_min": 0.65}        # 4-bit conversion (decision 73)
RUNNER_DEPS = ["mlx>=0.32.3", "mlx-lm>=0.32.0", "torch>=2.15.0", "transformers>=5.17", "safetensors", "numpy",
               "huggingface_hub", "fastapi", "uvicorn"]


def data_dir() -> Path:
    base = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")
    return Path(base).expanduser() / "owler"


def state_files() -> tuple[Path, Path]:
    d = paths.config_dir()
    return d / "categorizer.pid", d / "categorizer.log"


def apple_silicon() -> bool:
    return sys.platform == "darwin" and platform.machine() == "arm64"


def health(base_url: str, timeout: float = 3.0) -> dict | None:
    """The runner's /health answer, or None. `base_url` ends in /v1, like the profile's."""
    root = base_url.rstrip("/").removesuffix("/v1")
    try:
        r = httpx.get(f"{root}/health", timeout=timeout)
        return r.json() if r.status_code == 200 else None
    except (httpx.HTTPError, ValueError):
        return None


def status() -> dict:
    """What the profile binds as categorizer and whether it answers."""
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
    else:
        out["state"] = f"in-process ({spec.kind}): loads on first use"
    pid_file, log = state_files()
    if pid_file.exists():
        out["started_by_owler"] = {"pid": int(pid_file.read_text().strip() or 0), "log": str(log)}
    return out


def find_model_dir(given: Path | None) -> Path | None:
    cands = [given] if given else [Path.home() / ".omlx" / "models" / REPO, data_dir() / "models" / REPO]
    return next((p.expanduser() for p in cands if p and (p.expanduser() / "mlx_decision.py").is_file()), None)


def download(dest: Path) -> None:
    uvx = shutil.which("uvx")
    if not uvx:
        raise RuntimeError("uvx not found: install uv (https://docs.astral.sh/uv/) or pass --model-dir")
    dest.mkdir(parents=True, exist_ok=True)
    subprocess.run([uvx, "--from", "huggingface_hub", "hf", "download", REPO, "--local-dir", str(dest)], check=True)
    if not (dest / "mlx_decision.py").is_file():
        raise RuntimeError(f"{REPO} downloaded to {dest} but has no mlx_decision.py")


def runner_command(model_dir: Path, port: int) -> list[str]:
    uv = shutil.which("uv")
    if not uv:
        raise RuntimeError("uv not found: install it from https://docs.astral.sh/uv/")
    argv = [uv, "run", "--isolated", "--no-project", "--python", "3.12"]
    for d in RUNNER_DEPS:
        argv += ["--with", d]
    return argv + ["python", str(model_dir / "mlx_decision.py"), "--host", "127.0.0.1", "--port", str(port)]


def start(model_dir: Path, port: int, wait: float = 180.0) -> dict:
    """Start the runner in the background and wait for /health. The first start also builds its environment."""
    pid_file, log = state_files()
    log.parent.mkdir(parents=True, exist_ok=True)
    work = Path(os.environ.get("TMPDIR", "/tmp")) / "owler-categorizer"       # never a folder with stray .py files
    work.mkdir(parents=True, exist_ok=True)
    env = {**os.environ, "HF_HUB_OFFLINE": "1"}
    with log.open("ab") as out:
        p = subprocess.Popen(runner_command(model_dir, port), cwd=work, env=env, stdout=out, stderr=subprocess.STDOUT,
                             stdin=subprocess.DEVNULL, start_new_session=True)
    pid_file.write_text(str(p.pid))
    url = f"http://127.0.0.1:{port}/v1"
    t0 = time.monotonic()
    while time.monotonic() - t0 < wait:
        h = health(url, timeout=2)
        if h:
            return {"pid": p.pid, "base_url": url, "model": h.get("model"), "log": str(log),
                    "seconds": round(time.monotonic() - t0, 1)}
        if p.poll() is not None:
            raise RuntimeError(f"the categorizer runner exited with {p.returncode}; see {log}")
        time.sleep(2)
    raise RuntimeError(f"the categorizer runner did not answer on {url} within {wait:.0f}s; see {log}")


def stop() -> dict:
    pid_file, _ = state_files()
    if not pid_file.exists():
        return {"stopped": None, "note": "no categorizer started by owler"}
    pid = int(pid_file.read_text().strip() or 0)
    try:
        os.killpg(pid, signal.SIGTERM)
    except ProcessLookupError:
        pass
    pid_file.unlink(missing_ok=True)
    return {"stopped": pid}


def bind(base_url: str, model: str) -> dict:
    """Bind the started runner as the profile's categorizer. Returns where and what changed."""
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
    raw.setdefault("engines", {})[ENGINE] = {"kind": "http_systemone", "base_url": base_url, "model": model,
                                             "thresholds": dict(THRESHOLDS)}
    raw.setdefault("roles", {})["categorizer"] = ENGINE
    head = ("# Models profile. `owler categorizer setup` bound the categorizer here (decision 82); the previous file "
            f"is {backup.name if backup else 'none (written from profiles/claude-agent.yaml)'}.\n")
    f.write_text(head + yaml.safe_dump(raw, sort_keys=False, allow_unicode=True))
    load_models(f)                                                     # still valid
    return {"profile": str(f), "backup": str(backup) if backup else None, "engine": ENGINE}


def setup(model_dir: Path | None = None, port: int = 8000, trust_remote_code: bool = False,
          download_ok: bool = True, write_profile: bool = True) -> dict:
    st = status()
    if st["state"] == "running" or st["state"].startswith("in-process"):
        return {"action": "none", "reason": "a categorizer is already set", **st}
    if not apple_silicon():
        raise RuntimeError("automatic setup needs Apple Silicon (MLX). Elsewhere install `owler[torch]` and bind an "
                           "engine of kind transformers_classifier (path: the original Decision-2.0 folder, "
                           "trust_remote_code: true) as categorizer; or keep kind none")
    if st["state"] == "unreachable" and st["base_url"]:
        from urllib.parse import urlparse
        u = urlparse(st["base_url"])
        if u.hostname in ("localhost", "127.0.0.1") and u.port:
            port = u.port                                              # start it where the profile already points
    folder = find_model_dir(model_dir)
    downloaded = False
    if folder is None:
        if model_dir or not download_ok:
            raise FileNotFoundError(f"no mlx_decision.py in {model_dir or 'the known folders'}; drop --no-download "
                                    f"to fetch {REPO}")
        folder = data_dir() / "models" / REPO
        download(folder)
        downloaded = True
    if not trust_remote_code:
        py = sorted(str(p.relative_to(folder)) for p in folder.rglob("*.py") if "__pycache__" not in p.parts)
        raise PermissionError(f"the runner executes Python from {folder} ({', '.join(py)}). Read it, then rerun with "
                              "--trust-remote-code")
    run = start(folder, port)
    out = {"action": "started", "model_dir": str(folder), "downloaded": downloaded, **run}
    already = st["state"] == "unreachable" and st["model"] == run["model"]   # the profile points here: started on its port
    if write_profile and not already:
        out["bound"] = bind(run["base_url"], run["model"])
    return out
