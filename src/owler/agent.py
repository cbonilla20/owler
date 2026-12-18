"""Extraction by a coding agent (engine kind `agent`, decision 74).

No model server: Owler writes the S1 prompts an ingest needs, a coding agent (e.g. Claude Code subagents on Haiku)
answers them, and Owler loads the answers into the store's cache under the engine's model name. `owler ingest` then
replays them through the unchanged pipeline (quote grounding, modality, gate, categorizer if any), so an agent's
answers are checked exactly like a local model's.

1. `owler agent prompts PATH --kind K [--discover] --out DIR`: a dry run in a throwaway store records every prompt
   the store has no answer for and writes `batch-NNN.json` files plus `TASK.md` (the instructions for the agent).
2. The agent answers each batch into `answers-NNN.json`: one JSON object mapping each item's key to its answer.
3. `owler agent answers DIR`: validates every answer against its output schema and loads it into the cache.
4. `owler ingest PATH --kind K [--discover]` as usual.
"""

from __future__ import annotations

import copy
import json
import shutil
import tempfile
from pathlib import Path

import duckdb
import jsonschema

from .config import Config

TASK = """\
You are acting as the fact-extraction model of a pipeline. Read ONLY this file: {batch} . Do not open, list or
search any other file or directory.

The file has: "system" (your instruction as the extractor: follow it exactly, including any discovery-mode part),
"output_schema" (a JSON Schema every answer must conform to), and "items" (each with a "key" and a "user" input: a
schema card listing allowed classes and predicates, then a document chunk after "Text:").

For EACH item, independently, do what "system" says on that item's "user" text and produce one JSON object
conforming exactly to "output_schema" (an object {{"facts": [...]}}; every required field present, enums respected,
no extra fields; use "" for string fields that do not apply; {{"facts": []}} if nothing applies). What matters most:
use only the classes and predicates allowed in that item's card (or 'other' / 'Other' when the system instruction
allows them); "quote" is copied character for character from that item's Text (the phrase or sentence stating the
fact); names are written exactly as in the text; no invented facts; "modality" as the system instruction says.

{discover_note}Write the result with the Write tool to {answers} as ONE JSON object mapping each item's "key" to its answer object,
e.g. {{"<key1>": {{"facts": [...]}}, "<key2>": {{"facts": []}}}}. Include every key from the batch file; the file
must be valid JSON: after writing, parse it (e.g. `python3 -c "import json; json.load(open('<answers file>'))"`) and
fix it if that fails. Reply with only the number of items answered and the total number of facts.
"""


def collect_prompts(cfg: Config, files: list, kind: str, discover: bool = False, conn=None) -> list[dict]:
    """Prompts an ingest of `files` would send that the store has no answer for. Runs in a throwaway store
    (hash embeddings, no categorizer, empty answers), so the real store is only read: through `conn` when the caller
    already has it open (the ingest pre-pass, decision 78), else read-only from disk."""
    from .engine import Engine  # the write path loads mappers; imported here so readers never need it

    tmp = Path(tempfile.mkdtemp(prefix="owler-agent-"))
    bucket: dict[str, dict] = {}
    try:
        t = copy.copy(cfg)
        t.home, t.embed_provider, t.decision_kind = tmp, "hash", "none"
        eng = Engine(t, decision=False)
        try:
            eng.llm.collect = bucket
            if discover:
                eng.discoverer().llm.collect = bucket
            for f in files:      # local paths, or objects already read from a bucket (decision 112)
                if isinstance(f, Path | str):
                    eng.ingest_file(Path(f), kind, force=True, discover=discover)
                else:
                    eng.ingest_blob(f, kind, force=True, discover=discover)
        finally:
            eng.close()
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    answered = set()
    if bucket and (conn is not None or cfg.db_path.exists()):
        c = conn if conn is not None else duckdb.connect(str(cfg.db_path), read_only=True)
        try:
            keys = list(bucket)
            answered = {r[0] for r in c.execute(
                f"SELECT key FROM llm_cache WHERE key IN ({','.join('?' * len(keys))})", keys).fetchall()}
        finally:
            if conn is None:
                c.close()
    return [p for k, p in bucket.items() if k not in answered]


DISCOVER_NOTE = """\
These prompts are in DISCOVERY MODE: the point is to find what the schema is missing. For every clear relation or
kind of thing the text states, emit a fact: use an allowed predicate and class when one fits, and otherwise
predicate 'other' with the relation as a short verb phrase in 'relation' (e.g. 'is stored in', 'triggers', 'is a
type of', 'is computed from') and/or class 'Other' with the kind in 'subject_kind' / 'object_kind' (e.g. 'business
object', 'process step', 'role', 'rule', 'metric', 'table'). Steps of a flow, definitions, lists of what something
contains and statements about people or rules are all candidates. Still quote verbatim and invent nothing.

"""


def write_batches(prompts: list[dict], out: Path, size: int = 15) -> dict:
    """`batch-NNN.json` files of at most `size` prompts sharing one system text and output schema, and `TASK.md`."""
    out.mkdir(parents=True, exist_ok=True)
    if any(out.glob("batch-*.json")):
        raise FileExistsError(f"{out} already holds batch files: use an empty folder")
    groups: dict[tuple[str, str], list[dict]] = {}
    for p in prompts:
        groups.setdefault((p["system"], json.dumps(p["schema"], sort_keys=True)), []).append(p)
    names = []
    for items in groups.values():
        for i in range(0, len(items), size):
            part = items[i : i + size]
            name = f"batch-{len(names) + 1:03d}.json"
            (out / name).write_text(json.dumps({
                "model": part[0]["model"], "system": part[0]["system"], "output_schema": part[0]["schema"],
                "items": [{"key": p["key"], "user": p["user"]} for p in part]}, indent=1))
            names.append(name)
    (out / "TASK.md").write_text(
        "# Task for each batch (decision 74)\n\nGive one agent per batch the text below, with {batch} and {answers} "
        "replaced by the absolute paths of `batch-NNN.json` and `answers-NNN.json`.\n\n---\n\n"
        + TASK.replace("{{", "{").replace("}}", "}").replace(
            "{discover_note}", DISCOVER_NOTE if any("Discovery mode" in p["system"] for p in prompts) else ""))
    return {"out": str(out), "prompts": len(prompts), "batches": len(names),
            "model": prompts[0]["model"] if prompts else None}


def import_answers(conn, folder: Path) -> dict:
    """Validate `answers-NNN.json` against `batch-NNN.json` and load valid answers into `llm_cache` (one writer).
    A missing or invalid answer is reported and skipped: `owler ingest` will name it until it is answered."""
    stats = {"batches": 0, "answered": 0, "missing": 0, "invalid": 0, "facts": 0, "quotes_not_in_text": 0,
             "missing_batches": [], "invalid_keys": []}
    for bf in sorted(folder.glob("batch-*.json")):
        batch = json.loads(bf.read_text())
        stats["batches"] += 1
        af = folder / bf.name.replace("batch-", "answers-")
        if not af.exists():
            stats["missing"] += len(batch["items"])
            stats["missing_batches"].append(bf.name)
            continue
        try:
            answers = json.loads(af.read_text())
        except json.JSONDecodeError:
            stats["invalid"] += len(batch["items"])
            stats["invalid_keys"].append(af.name)
            continue
        for it in batch["items"]:
            a = answers.get(it["key"])
            if a is None:
                stats["missing"] += 1
                continue
            try:
                jsonschema.validate(a, batch["output_schema"])
            except jsonschema.ValidationError:
                stats["invalid"] += 1
                stats["invalid_keys"].append(it["key"][:12])
                continue
            text = " ".join(it["user"].split("\nText:\n", 1)[-1].split())
            for f in a.get("facts", []):
                stats["facts"] += 1
                stats["quotes_not_in_text"] += " ".join(f.get("quote", "").split()) not in text   # grounding refuses them
            conn.execute("INSERT OR REPLACE INTO llm_cache(key, response) VALUES(?,?)", (it["key"], json.dumps(a)))
            stats["answered"] += 1
    stats["invalid_keys"] = stats["invalid_keys"][:20]
    return stats
