"""Agent question battery (decision 94): the battery parses, scoring is exact, the runner records answers. Offline."""

import json
import sys
from pathlib import Path

from owler import questions
from owler.config import Config
from owler.store import Store

DOMAIN = Path(__file__).resolve().parents[1] / "examples" / "software-gold50"


def test_scoring_correctness_forbidden_names_and_citations(golden_store, tmp_path):
    qs = questions.load(DOMAIN / "questions.yaml")
    assert len(qs) == 10 and {q["id"] for q in qs} >= {"q01", "q07"}
    st = Store(Config.load(golden_store, DOMAIN), read_only=True)
    answers = {"q02": {"answer": 'Issue #45 was opened by @heidi.', "tokens": 900},
               "q07": "The CLI, the Embedding service and the S1 extractor depend on it; the Categorizer does not.",
               "q06": 'It depends on the Storage layer: "The Ingestion service depends on the Storage layer." and '
                      'the Gate. "The Ingestion service depends on the Moon."'}
    r = questions.score(qs, answers, st)
    by = {x["id"]: x for x in r["results"]}
    assert by["q02"]["correct"] and by["q02"]["tokens"] == 900
    assert not by["q07"]["correct"] and by["q07"]["forbidden"] == ["Categorizer"] and by["q07"]["recall"] == 1.0
    assert not by["q06"]["correct"] and by["q06"]["missing"] == ["Embedding service", "Mapper registry",
                                                                   "Parquet exporter", "Write lock"]
    assert (by["q06"]["citations"], by["q06"]["citations_verified"]) == (2, 1)
    assert r["answered"] == 3 and r["correct"] == 1 and r["tokens"] == 900
    assert not questions._has("ADR-30 and ADR-31", "ADR-3")                # whole names only
    odd = questions.score([{"id": "x", "question": "?", "expect": ["#33"]}],
                          {"x": 'see `file:adr-0010-use-duckdb.md` and #33, quoting "x". It says "fixes" #33.'}, st)
    assert odd["results"][0]["citations"] == 0                              # code spans and mispaired quotes
    st.close()


def test_runner_records_answers_from_any_command(tmp_path):
    qs = [{"id": "a", "question": "Who opened issue #45?", "expect": ["@heidi"]}]
    script = tmp_path / "agent.py"
    script.write_text("import json,sys; print(json.dumps({'result': 'opened by @heidi: ' + sys.argv[1][-21:], "
                      "'usage': {'input_tokens': 10, 'output_tokens': 5}}))")
    out = tmp_path / "answers.json"
    questions.run(qs, f"{sys.executable} {script} {{prompt}}", True, tmp_path, out)
    a = json.loads(out.read_text())["a"]
    assert a["answer"] == "opened by @heidi: Who opened issue #45?" and a["tokens"] == 15
    assert questions.score(qs, json.loads(out.read_text()))["correct"] == 1
