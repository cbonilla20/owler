"""S1 client: OpenAI-compatible chat with JSON-schema output and a record/replay cache."""

from __future__ import annotations

import hashlib
import json
import re

import httpx

from .config import Config
from .roles import auth_headers


class CacheMiss(RuntimeError):
    pass


class BadModelOutput(ValueError):
    """The model answered, but not with JSON that matches the schema. Never cached."""


class AgentAnswerMissing(CacheMiss):
    """An `agent` engine has no answer for this prompt yet: `owler agent prompts`, then `owler agent answers`."""


class LLM:
    def __init__(self, cfg: Config, conn, live: bool = True, replay_only: bool = False):
        self.cfg, self.conn, self.live, self.replay_only = cfg, conn, live, replay_only
        h = auth_headers(cfg.llm_key, cfg.llm_base_url or "")
        self.client = httpx.Client(base_url=cfg.llm_base_url or "", headers=h, timeout=900 if cfg.llm_json == "free" else 180)
        self.calls = self.hits = 0
        self.collect: dict | None = None   # `owler agent prompts`: record cache misses here instead of answering

    @staticmethod
    def cache_key(model: str, system: str, user: str, schema: dict) -> str:
        blob = json.dumps([model, system, user, schema], sort_keys=True)
        return hashlib.sha256(blob.encode()).hexdigest()

    def chat_json(self, system: str, user: str, schema: dict, name: str = "out") -> dict:
        ident = self.cfg.llm_model + ("" if self.cfg.llm_json == "schema" else "|free")
        if self.cfg.llm_template_kwargs:          # thinking on/off changes the answers: never replay one as the other
            ident += "|" + json.dumps(self.cfg.llm_template_kwargs, sort_keys=True)
        key = self.cache_key(ident, system, user, schema)
        agent = self.cfg.llm_kind == "agent"
        if not self.live or agent or self.collect is not None:
            row = self.conn.execute("SELECT response FROM llm_cache WHERE key=?", (key,)).fetchone()
            if row:
                self.hits += 1
                return json.loads(row["response"])
            if self.collect is not None:      # dry run: remember the prompt; an empty answer keeps the run going
                self.collect.setdefault(key, {"key": key, "model": ident, "system": system, "user": user,
                                              "schema": schema})
                return {"facts": []}
            if agent:
                raise AgentAnswerMissing(
                    f"no answer from agent engine {self.cfg.llm_model!r} for prompt {key[:12]}: run "
                    "`owler agent prompts` on these files, have the agent answer, then `owler agent answers`")
            if self.replay_only:
                raise CacheMiss(f"no cached S1 response for key {key[:12]} (replay-only mode)")
        if self.cfg.llm_json == "free":
            # Reasoning models skip their reasoning when decoding is schema-constrained (TwIL returned an empty list).
            # Let them think, then parse the JSON from the answer and validate it ourselves.
            user = (user + "\n\nReturn only one JSON object that follows this JSON Schema, with no commentary:\n"
                    + json.dumps(schema))
            body = {"model": self.cfg.llm_model, "temperature": 0, "max_tokens": 16000,
                    "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]}
        else:
            body = {
                "model": self.cfg.llm_model,
                "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
                "response_format": {"type": "json_schema", "json_schema": {"name": name, "strict": True, "schema": schema}},
                "temperature": 0,
            }
        if self.cfg.llm_template_kwargs:
            body["chat_template_kwargs"] = self.cfg.llm_template_kwargs
        if not (self.cfg.llm_base_url and self.cfg.llm_model):
            raise RuntimeError("no s1_extractor in the models profile: run `owler profile install NAME` "
                               "(see `owler profile list`), set OWLER_MODELS, or replay recorded answers")
        self.calls += 1
        r = self.client.post("/chat/completions", json=body)
        r.raise_for_status()
        choice = r.json()["choices"][0]
        # A reasoning model can spend the whole token budget thinking: no `content`, finish_reason "length".
        # That is a bad output for this chunk (counted, skipped), not a crash of the run.
        content = (choice.get("message") or {}).get("content") or ""
        import jsonschema
        try:
            if not content.strip():
                raise ValueError(f"empty answer (finish_reason={choice.get('finish_reason')})")
            out = _parse_json(content) if self.cfg.llm_json == "free" else json.loads(content)
            jsonschema.validate(out, schema)
        except (ValueError, jsonschema.ValidationError) as e:
            raise BadModelOutput(f"{type(e).__name__}: {str(e)[:200]}") from e
        self.conn.execute("INSERT OR REPLACE INTO llm_cache(key, response) VALUES(?,?)", (key, json.dumps(out)))
        return out


def _parse_json(text: str) -> dict:
    """Pull the first JSON object out of a model answer (handles ```json fences and stray prose)."""
    text = re.sub(r"^```(?:json)?|```$", "", text.strip(), flags=re.MULTILINE).strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        a, b = text.find("{"), text.rfind("}")
        if a < 0 or b <= a:
            raise
        return json.loads(text[a : b + 1])
