"""Where Owler looks for its files, so the CLI works from any folder.

Two kinds of setting, from two kinds of place:
- WHERE (the store and the domain): one folder per ontology in the workspace, `~/.owler/<name>/` (`OWLER_WORKSPACE`
  moves the workspace; `-w NAME` picks one, `default` when none is named). `--home DIR`, or `OWLER_HOME` and
  `OWLER_DOMAIN` from the environment or from the current project's `./.env`, still point at any folder.
- HOW (the model key, `models.yaml`) belongs to the user: `~/.config/owler/` (`OWLER_CONFIG_DIR` or
  `$XDG_CONFIG_HOME/owler` override it). A source checkout of Owler is a last fallback, for development.

Only `OWLER_*` keys are ever read from a `.env` file: running Owler inside another project must not load that
project's unrelated secrets into the process.
"""

from __future__ import annotations

import os
from pathlib import Path

LOCATION_KEYS = ("OWLER_HOME", "OWLER_DOMAIN")          # project-local: only from the environment or ./.env
_SRC_ROOT = Path(__file__).resolve().parents[2]


def config_dir() -> Path:
    if os.environ.get("OWLER_CONFIG_DIR"):
        return Path(os.environ["OWLER_CONFIG_DIR"]).expanduser()
    base = os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
    return Path(base).expanduser() / "owler"


def workspace_root() -> Path:
    """Where ontologies live, outside any project and outside Owler's checkout: `OWLER_WORKSPACE`, else `~/.owler`."""
    if os.environ.get("OWLER_WORKSPACE"):
        return Path(os.environ["OWLER_WORKSPACE"]).expanduser()
    return Path.home() / ".owler"


DEFAULT_ONTOLOGY = "default"


def source_root() -> Path | None:
    """The Owler checkout this code runs from (editable install or `uv run`), or None for an installed wheel."""
    r = _SRC_ROOT
    return r if (r / "pyproject.toml").exists() and (r / "src" / "owler").is_dir() else None


_PKG_DIR = Path(__file__).resolve().parent


def bundled(name: str) -> Path:
    """A folder shipped with Owler: from the checkout when running from one, else the copy inside the installed
    package (`pyproject.toml` force-includes `profiles/` and `examples/software-gold50/` into the wheel)."""
    r = source_root()
    return r / name if r else _PKG_DIR / "bundled" / name


def profiles_dir() -> Path:
    """The shipped models profiles (`owler profile list`)."""
    return bundled("profiles")


def reference_domain() -> Path | None:
    """The golden dataset shipped with Owler; used by `demo` and `smoke` when no domain is given."""
    d = bundled("examples") / "software-gold50"
    return d if (d / "schema.yaml").exists() else None


def _read_env(path: Path) -> dict[str, str]:
    out = {}
    for line in path.read_text().splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            k = k.strip().removeprefix("export ").strip()
            if k.startswith("OWLER_"):
                out[k] = v.strip().strip('"').strip("'")
    return out


def env_sources() -> list[tuple[Path, bool]]:
    """(.env file, may it set location keys?) in precedence order; the first file to set a key wins."""
    out = [(Path.cwd() / ".env", True), (config_dir() / ".env", False)]
    r = source_root()
    if r and (r / ".env").resolve() != (Path.cwd() / ".env").resolve():
        out.append((r / ".env", False))
    return out


def load_env() -> list[str]:
    """Fill missing OWLER_* variables from the .env files above. Real environment variables always win.
    Relative paths in ./.env are resolved against the current folder. Returns the files that were read."""
    used = []
    for path, location_ok in env_sources():
        if not path.is_file():
            continue
        used.append(str(path))
        for k, v in _read_env(path).items():
            if k in LOCATION_KEYS and not location_ok:
                continue                                    # a user or checkout .env never picks the store
            os.environ.setdefault(k, v)
    return used


def models_candidates() -> list[Path]:
    """`models.yaml` search order after OWLER_MODELS. The current folder is not trusted."""
    out = [config_dir() / "models.yaml"]
    r = source_root()
    if r:
        out.append(r / "models.yaml")
    return out


def resolve_saved_domain(p: Path) -> Path:
    """Domain paths saved by older versions were relative to the folder `init` ran in (usually the checkout)."""
    if p.is_absolute() or p.exists():
        return p
    r = source_root()
    return r / p if r and (r / p).exists() else p
