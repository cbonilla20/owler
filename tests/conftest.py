"""Tests replay recorded model answers, so they load the profile those answers were recorded with
(examples/software-gold50/recorded-with.yaml), never the models profile of the machine they run on."""

from pathlib import Path

import pytest

RECORDED = Path(__file__).resolve().parents[1] / "examples" / "software-gold50" / "recorded-with.yaml"


@pytest.fixture(autouse=True)
def _recorded_models_profile(monkeypatch):
    monkeypatch.setenv("OWLER_MODELS", str(RECORDED))
