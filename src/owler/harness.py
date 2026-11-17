"""Headless coding-agent calls for `agent` engines (decision 78): `owler ingest` answers its own prompts.

When the S1 extractor or discoverer is an `agent` engine with a `harness` in the models profile, `answer_missing`
runs before the ingest: it collects the prompts the store has no answer for (`agent.collect_prompts`), writes them in
batches under `<home>/agent-runs/`, answers each batch with one headless call, loads the valid answers into the cache
(`agent.import_answers`), and the ingest then replays them through the unchanged pipeline. Every call is logged to
the run folder's `run-log.jsonl` (tokens, cost if the harness reports it, seconds, error).

Layers, so another coding harness needs only an adapter:

- `Task` / `Result`: what one call gets and gives back, independent of the harness.
- `Harness`: the adapter interface, one method `answer(task) -> Result`.
- `SubprocessHarness`: base for any CLI harness. Subclasses give `command(task, files)` and, if the output is not the
  bare answers JSON, `parse(stdout, task)`. The prompt goes on stdin.
- `ClaudeCode`: Claude Code (`claude -p`) with no tools, no MCP and no settings, structured output and usage.
- `Command`: any CLI from a `cmd` template in the profile, no code.
- Your own: subclass `Harness` or `SubprocessHarness` in an installed package and register it under the entry point
  group `owler.harnesses` (e.g. `my-cli = my_pkg.owler:MyHarness`); the profile names it (`harness: {name: my-cli}`).
  The profile never names an import path (see roles.py).
"""

from __future__ import annotations

import json
import os
import subprocess
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path

import jsonschema

from .agent import DISCOVER_NOTE

HEADLESS_TASK = """\
You are the fact-extraction model of a pipeline. The user message is a JSON list of items, each with a "key" and a
"user" input: a schema card listing allowed classes and predicates, then a document chunk after "Text:".

For EACH item, independently, follow the extractor instruction below on that item's "user" text and produce one
answer object {{"facts": [...]}} conforming to the item's output schema: every required field present, enums
respected, no extra fields, "" for string fields that do not apply, {{"facts": []}} if nothing applies. Use only the
classes and predicates allowed in that item's card (or 'other' / 'Other' when the instruction allows them); "quote" is
copied character for character from that item's Text; names are written exactly as in the text; invent nothing.

{discover_note}Reply with ONE JSON object mapping each item's "key" to its answer object, covering every key, and nothing else.

Extractor instruction:
{system}
"""


@dataclass
class Task:
    """One batch, ready for a headless call. `system` is stable across batches of a run (cacheable prefix)."""
    batch: str                 # file name, e.g. batch-001.json
    model: str                 # model the harness should use
    system: str                # instruction (HEADLESS_TASK filled with the batch's extractor instruction)
    prompt: str                # user message: the items as JSON
    keys: list[str]
    item_schema: dict          # JSON Schema of one answer
    effort: str | None = None
    timeout: float = 900

    @property
    def answers_schema(self) -> dict:
        """JSON Schema of the whole reply: one answer per key."""
        return {"type": "object", "properties": dict.fromkeys(self.keys, self.item_schema),
                "required": list(self.keys), "additionalProperties": False}


@dataclass
class Result:
    answers: dict | None = None
    usage: dict = field(default_factory=dict)     # input, cache_write, cache_read, output, thinking (when known)
    cost_usd: float | None = None                 # as reported by the harness, else None
    seconds: float = 0.0
    error: str | None = None
    raw: str = ""                                 # first 2,000 characters of the output, kept when the call fails


class Harness:
    """Adapter interface: answer one batch headlessly. Implementations must be safe to call from several threads."""
    name = "harness"

    def __init__(self, model: str | None = None, effort: str | None = None, timeout: float = 900, **options):
        self.model, self.effort, self.timeout, self.options = model, effort, timeout, options

    def answer(self, task: Task) -> Result:
        raise NotImplementedError


def extract_json(text: str) -> dict | None:
    """The answers object from a harness's text output: the whole text, or the outermost {...} in it."""
    for candidate in (text, text[text.find("{"): text.rfind("}") + 1] if "{" in text else ""):
        try:
            v = json.loads(candidate)
            if isinstance(v, dict):
                return v
        except (json.JSONDecodeError, ValueError):
            pass
    return None


class SubprocessHarness(Harness):
    """A harness driven as a CLI: prompt on stdin, answers (or a JSON envelope) on stdout."""
    name = "subprocess"

    def command(self, task: Task, files: dict[str, str]) -> list[str]:
        """argv for one call. `files` holds `system_file` and `schema_file`, temporary files with the system text and
        the answers schema, for harnesses that take them by path."""
        raise NotImplementedError

    def parse(self, stdout: str, task: Task) -> Result:
        return Result(answers=extract_json(stdout))

    def env(self) -> dict[str, str] | None:
        return None

    def answer(self, task: Task) -> Result:
        with tempfile.TemporaryDirectory(prefix="owler-harness-") as tmp:
            files = {"system_file": str(Path(tmp) / "system.md"), "schema_file": str(Path(tmp) / "schema.json")}
            Path(files["system_file"]).write_text(task.system)
            Path(files["schema_file"]).write_text(json.dumps(task.answers_schema))
            t0 = time.monotonic()
            try:
                p = subprocess.run(self.command(task, files), input=task.prompt, capture_output=True, text=True, check=False,
                                   timeout=task.timeout, env=self.env(), cwd=tmp)
            except subprocess.TimeoutExpired:
                return Result(seconds=time.monotonic() - t0, error=f"timeout after {task.timeout:.0f}s")
            except OSError as e:
                return Result(seconds=time.monotonic() - t0, error=f"cannot start harness: {e}")
            secs = time.monotonic() - t0
        if p.returncode != 0 and not p.stdout.strip():
            return Result(seconds=secs, error=f"exit {p.returncode}: {p.stderr.strip()[-500:]}", raw=p.stderr[:2000])
        r = self.parse(p.stdout, task)
        r.seconds = secs
        if r.answers is None and not r.error:
            r.error = f"no JSON object in the output (exit {p.returncode})"
        if r.error:
            r.raw = p.stdout[:2000]
        return r


class ClaudeCode(SubprocessHarness):
    """Claude Code in print mode. No tools, no MCP servers, no settings sources (so no user hooks or plugins), no
    slash commands, no saved session: the call carries ~1K tokens of harness context instead of the ~20K a subagent
    does. `--json-schema` makes the reply a validated object. Options: `executable` (default `claude`), `bare`
    (adds `--bare`: also skips CLAUDE.md and keychain, needs ANTHROPIC_API_KEY), `extra_args` (list)."""
    name = "claude-code"

    def command(self, task: Task, files: dict[str, str]) -> list[str]:
        argv = [self.options.get("executable", "claude"), "-p", "--model", task.model, "--output-format", "json",
                "--tools", "", "--strict-mcp-config", "--disable-slash-commands", "--setting-sources", "",
                "--no-session-persistence", "--system-prompt", task.system,
                "--json-schema", json.dumps(task.answers_schema)]
        if task.effort:
            argv += ["--effort", task.effort]
        if self.options.get("bare"):
            argv.append("--bare")
        return argv + list(self.options.get("extra_args") or [])

    def parse(self, stdout: str, task: Task) -> Result:
        try:
            env = json.loads(stdout)
        except json.JSONDecodeError:
            return Result(error="output is not Claude Code's JSON envelope")
        u = env.get("usage") or {}
        usage = {"input": u.get("input_tokens", 0), "cache_write": u.get("cache_creation_input_tokens", 0),
                 "cache_read": u.get("cache_read_input_tokens", 0), "output": u.get("output_tokens", 0),
                 "thinking": (u.get("output_tokens_details") or {}).get("thinking_tokens", 0),
                 "turns": env.get("num_turns")}
        answers = env.get("structured_output")
        if not isinstance(answers, dict):
            answers = extract_json(env.get("result") or "")
        err = None
        if env.get("is_error") or env.get("subtype") not in (None, "success"):
            err = f"{env.get('subtype')}: {env.get('api_error_status') or (env.get('result') or '')[:300]}"
        return Result(answers=answers, usage=usage, cost_usd=env.get("total_cost_usd"), error=err)


class Command(SubprocessHarness):
    """Any CLI harness from a command template, no code. Placeholders: {model}, {effort}, {system_file},
    {schema_file}. The template is split like a shell line (no shell runs it); the prompt goes on stdin and the
    answers JSON is read from stdout. Example: `--cmd 'my-agent --model {model} --instructions {system_file}'`."""
    name = "command"

    def command(self, task: Task, files: dict[str, str]) -> list[str]:
        import shlex
        tpl = self.options.get("cmd")
        if not tpl:
            raise ValueError("harness 'command' needs --cmd TEMPLATE")
        vals = {"model": task.model, "effort": task.effort or "", **files}
        return [part.format(**vals) for part in shlex.split(tpl)]


HARNESSES: dict[str, type[Harness]] = {"claude-code": ClaudeCode, "command": Command}
ENTRY_POINT_GROUP = "owler.harnesses"


def harness_class(name: str) -> type[Harness]:
    """A built-in harness, or one an installed package registers under the entry point group `owler.harnesses`."""
    if name in HARNESSES:
        return HARNESSES[name]
    from importlib.metadata import entry_points
    for ep in entry_points(group=ENTRY_POINT_GROUP):
        if ep.name == name:
            cls = ep.load()
            if not (isinstance(cls, type) and issubclass(cls, Harness)):
                raise TypeError(f"entry point {name!r} is not a subclass of owler.harness.Harness")
            return cls
    known = sorted(HARNESSES) + sorted(ep.name for ep in entry_points(group=ENTRY_POINT_GROUP))
    raise ValueError(f"unknown harness {name!r}: one of {known}")


def load_harness(name: str, **options) -> Harness:
    return harness_class(name)(**options)


def make_task(batch_file: Path, model: str | None = None, effort: str | None = None, timeout: float = 900) -> Task:
    b = json.loads(batch_file.read_text())
    discover = "Discovery mode" in b["system"]
    system = HEADLESS_TASK.replace("{{", "{").replace("}}", "}").replace(
        "{discover_note}", DISCOVER_NOTE if discover else "").replace("{system}", b["system"])
    items = [{"key": it["key"], "user": it["user"]} for it in b["items"]]
    if not (model or b.get("model")):
        raise ValueError(f"{batch_file.name} names no model: pass the harness a model")
    return Task(batch=batch_file.name, model=model or b["model"], system=system,
                prompt=json.dumps(items, ensure_ascii=False, indent=1), keys=[it["key"] for it in items],
                item_schema=b["output_schema"], effort=effort, timeout=timeout)


def check_answers(task: Task, answers: dict) -> list[str]:
    """Keys missing or not conforming to the item schema (the same check `owler agent answers` applies)."""
    bad = []
    for k in task.keys:
        try:
            jsonschema.validate(answers[k], task.item_schema)
        except (KeyError, jsonschema.ValidationError):
            bad.append(k[:12])
    return bad


def run_batches(folder: Path, harness: Harness, jobs: int = 8, retries: int = 1, force: bool = False,
                limit: int | None = None) -> dict:
    """Answer every batch in `folder` that has no `answers-NNN.json` yet (all with `force`), `jobs` at a time.
    A batch is written only when every key is present and valid; otherwise it is retried, then reported."""
    batches = sorted(folder.glob("batch-*.json"))
    todo = [b for b in batches if force or not (folder / b.name.replace("batch-", "answers-")).exists()]
    if limit is not None:
        todo = todo[:limit]
    log_path, lock = folder / "run-log.jsonl", threading.Lock()
    tot = {"input": 0, "cache_write": 0, "cache_read": 0, "output": 0, "thinking": 0}
    summary = {"harness": harness.name, "batches": len(batches), "to_answer": len(todo), "answered": 0,
               "failed": [], "items": 0, "cost_usd": 0.0, "cost_known": True}
    models: set[str] = set()

    def one(bf: Path) -> None:
        task = make_task(bf, harness.model, harness.effort, harness.timeout)
        for attempt in range(retries + 1):
            r = harness.answer(task)
            bad = check_answers(task, r.answers) if r.answers is not None and not r.error else []
            ok = r.answers is not None and not r.error and not bad
            rec = {"batch": bf.name, "attempt": attempt + 1, "harness": harness.name, "model": task.model,
                   "items": len(task.keys), "ok": ok, "seconds": round(r.seconds, 1), "usage": r.usage,
                   "cost_usd": r.cost_usd, "error": r.error or (f"invalid or missing keys: {bad[:5]}" if bad else None),
                   "at": time.strftime("%Y-%m-%dT%H:%M:%S")}
            if not ok and r.raw:
                rec["raw"] = r.raw[:500]
            with lock:
                with log_path.open("a") as f:
                    f.write(json.dumps(rec) + "\n")
                for k in tot:
                    tot[k] += int(r.usage.get(k) or 0)
                if r.cost_usd is None:
                    summary["cost_known"] = False
                else:
                    summary["cost_usd"] += r.cost_usd
                models.add(task.model)
            if ok:
                out = folder / bf.name.replace("batch-", "answers-")
                tmp = out.with_suffix(".json.tmp")
                tmp.write_text(json.dumps({k: r.answers[k] for k in task.keys}, ensure_ascii=False))
                os.replace(tmp, out)
                with lock:
                    summary["answered"] += 1
                    summary["items"] += len(task.keys)
                return
        with lock:
            summary["failed"].append(bf.name)

    t0 = time.monotonic()
    with ThreadPoolExecutor(max_workers=max(1, jobs)) as pool:
        list(pool.map(one, todo))
    summary.update(tokens=tot, seconds=round(time.monotonic() - t0, 1), models=sorted(models),
                   cost_usd=round(summary["cost_usd"], 4), log=str(log_path))
    summary["failed"].sort()
    return summary


def answer_missing(cfg, conn, files: list[Path], kind: str, discover: bool = False) -> dict | None:
    """Before an ingest: answer, through each role's harness, the S1 prompts the store has no answer for, and load
    the valid answers into `conn`'s cache. None when no role is an `agent` engine with a harness. Prompts of a batch
    that failed stay unanswered: the ingest then stops at them (AgentAnswerMissing) and a rerun asks only for those."""
    from .agent import collect_prompts, import_answers, write_batches
    roles = [cfg] + ([cfg.for_role("s1_discoverer")] if discover else [])
    by_model = {c.llm_model: c.llm_harness for c in roles if c.llm_kind == "agent" and c.llm_harness}
    if not by_model:
        return None
    prompts = collect_prompts(cfg, files, kind, discover, conn=conn)
    out = {"prompts": len(prompts), "runs": []}
    stamp = time.strftime("%Y%m%d-%H%M%S")
    for model, h in by_model.items():
        mine = [p for p in prompts if p["model"] == model]
        if not mine:
            continue
        folder = Path(cfg.home) / "agent-runs" / f"{stamp}-{model.replace('/', '_')}"
        write_batches(mine, folder, h["batch"])
        harness = load_harness(h["name"], model=h["model"] or model, effort=h["effort"], timeout=h["timeout"],
                               cmd=h["cmd"], bare=h["bare"])
        run = run_batches(folder, harness, jobs=h["jobs"], retries=h["retries"])
        loaded = import_answers(conn, folder)
        out["runs"].append({"model": model, "harness": h["name"], "folder": str(folder), "prompts": len(mine),
                            "batches": run["batches"], "loaded": loaded["answered"], "failed": run["failed"],
                            "tokens": run["tokens"], "cost_usd": run["cost_usd"] if run["cost_known"] else None,
                            "seconds": run["seconds"], "quotes_not_in_text": loaded["quotes_not_in_text"]})
    return out


__all__ = [
    "HARNESSES",
    "ClaudeCode",
    "Command",
    "Harness",
    "Result",
    "SubprocessHarness",
    "Task",
    "check_answers",
    "load_harness",
    "make_task",
    "run_batches",
]
