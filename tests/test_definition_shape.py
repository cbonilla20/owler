"""Free-text definitions must look like definitions (decision 71). Parsers and filters are tested as functions."""

import pytest

from owler.models import Candidate, Ref
from owler.pipeline import DefinitionShapeFilter
from owler.schema import load_schema

TEXT = """## Page cache

Keeps rendered report pages in memory for ten minutes.

The Report renderer is the service that turns queries into PDF pages.

- `cache_ttl` is required in prod.
- Library
"""

F = DefinitionShapeFilter({"definition"})


def check(subject, text, quote, origin="s1"):
    return F.check(Candidate(Ref("Component", None, subject), "definition", text, quote=quote, origin=origin), TEXT)


def test_heading_and_x_is_definitions_pass():
    q = "Keeps rendered report pages in memory for ten minutes."
    assert check("Page cache", q, q) is None
    assert check("Report renderer", "the service that turns queries into PDF pages",
                 "the service that turns queries into PDF pages") is None


def test_usage_notes_values_and_other_terms_fail():
    assert check("cache_ttl", "is required in prod.", "is required in prod.") == "not_a_definition"
    assert check("Page cache", "Library", "Library") == "not_a_definition"
    q = "the service that turns queries into PDF pages"
    assert check("Page cache", q, q) == "not_a_definition"           # the neighbouring term's definition


def test_only_s1_and_listed_predicates_are_checked():
    assert check("Page cache", "Library", "Library", origin="s0") is None
    assert DefinitionShapeFilter(set()).check(
        Candidate(Ref("Component", None, "x"), "definition", "y", quote="y", origin="s1"), TEXT) is None


def test_shape_definition_needs_a_string_range(tmp_path):
    (tmp_path / "schema.yaml").write_text("""version: t
extends: [core]
predicates:
  definition: {domain: Component, range: Component, s1: true, shape: definition}
sources: {doc: {format: markdown, s1: true}}
""")
    with pytest.raises(ValueError, match="shape definition"):
        load_schema(tmp_path / "schema.yaml")
