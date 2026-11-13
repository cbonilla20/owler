"""Models-profile settings that change what is sent to a model server (decision 54)."""

import json

import httpx
import pytest
import yaml

from owler.config import Config
from owler.db import connect, init_db
from owler.llm import LLM
from owler.roles import ModelsFile

SCHEMA = {"type": "object", "properties": {"ok": {"type": "boolean"}}, "required": ["ok"], "additionalProperties": False}


def _profile(tmp_path, **chat):
    tmp_path.mkdir(parents=True, exist_ok=True)
    p = tmp_path / "models.yaml"
    p.write_text(yaml.safe_dump({"version": 1, "engines": {
        "gen": {"kind": "openai_chat", "base_url": "http://localhost:9/v1", "model": "m", **chat}},
        "roles": {"s1_extractor": "gen"}}))
    return p


def _llm(tmp_path, profile, sent):
    cfg = Config(home=tmp_path / "h", models_file=str(profile))
    def handler(req):
        sent.append(json.loads(req.content))
        msg = {"role": "assistant", "content": '{"ok": true}', "reasoning_content": "thinking..."}
        return httpx.Response(200, json={"choices": [{"message": msg}]})
    cfg.home.mkdir(parents=True, exist_ok=True)
    conn = connect(cfg)
    init_db(conn, cfg.embed_dim, "hash")
    llm = LLM(cfg, conn, live=False)
    llm.client = httpx.Client(base_url=cfg.llm_base_url, transport=httpx.MockTransport(handler))
    return llm


def test_chat_template_kwargs_reach_the_server_and_tag_the_cache(tmp_path):
    sent = []
    plain = _llm(tmp_path / "a", _profile(tmp_path / "a", json_mode="free"), sent)
    think = _llm(tmp_path / "b", _profile(tmp_path / "b", json_mode="free", chat_template_kwargs={"enable_thinking": True}), sent)

    assert plain.chat_json("s", "u", SCHEMA) == {"ok": True}
    assert think.chat_json("s", "u", SCHEMA) == {"ok": True}       # reasoning stays out of the parsed answer
    assert "chat_template_kwargs" not in sent[0]
    assert sent[1]["chat_template_kwargs"] == {"enable_thinking": True}
    # same prompt, thinking on vs off: different cache entries, so one is never replayed as the other
    k_plain = plain.cache_key("m|free", "s", "u", SCHEMA)
    k_think = think.cache_key('m|free|{"enable_thinking": true}', "s", "u", SCHEMA)
    assert k_plain != k_think
    assert plain.conn.execute("SELECT count(*) AS n FROM llm_cache WHERE key=?", (k_plain,)).fetchone()["n"] == 1
    assert think.conn.execute("SELECT count(*) AS n FROM llm_cache WHERE key=?", (k_think,)).fetchone()["n"] == 1


def test_chat_template_kwargs_only_on_chat_engines():
    with pytest.raises(ValueError, match="chat_template_kwargs"):
        ModelsFile.model_validate({"engines": {"e": {"kind": "hash", "dim": 8, "chat_template_kwargs": {"x": 1}}},
                                   "roles": {"embedder": "e"}})


def test_thinking_that_runs_out_of_tokens_is_a_bad_output_not_a_crash(tmp_path):
    """A reasoning model can spend its whole budget thinking: no `content` at all (seen with Spark-X2.6-4B)."""
    from owler.llm import BadModelOutput

    llm = _llm(tmp_path, _profile(tmp_path, json_mode="free"), [])
    msg = {"role": "assistant", "reasoning_content": "thinking..."}
    llm.client = httpx.Client(base_url="http://localhost:9/v1", transport=httpx.MockTransport(
        lambda req: httpx.Response(200, json={"choices": [{"message": msg, "finish_reason": "length"}]})))
    with pytest.raises(BadModelOutput, match="empty answer"):
        llm.chat_json("s", "u", SCHEMA)
