"""Names a quote only lists side by side are not related (decision 58). Offline."""

import pytest

from owler.models import Candidate, Ref
from owler.pipeline import CoListedFilter


def _cand(s, p, o, quote, origin="s1"):
    return Candidate(Ref("Component", label=s), p, Ref("Component", label=o), quote=quote, origin=origin)


@pytest.mark.parametrize("s,o,quote", [
    ("Cache", "Queue", "Infra: Cache, Search, Queue"),
    ("Overview", "Trends", "- **Tabs**: `Overview` / `Trends` / `Scoring`"),
    ("web_search", "news_search", "Web tools: web_search, news_search and web_extract (beta)"),
    ("Grafana", "Prometheus", "| Grafana | Prometheus | Loki |"),
])
def test_listed_names_are_refused(s, o, quote):
    assert CoListedFilter().check(_cand(s, "dependsOn", o, quote), quote) == "co_listed"


@pytest.mark.parametrize("s,o,quote", [
    ("API", "Postgres", "The API depends on: Postgres, Redis"),            # subject outside the list
    ("Scheduler", "Queue", "The Scheduler reads the Queue, then the Cache."),  # a sentence, not a list
    ("Overview", "Dashboard", "Dashboard tabs: Overview, Trends"),        # the object names the list
])
def test_stated_relations_pass(s, o, quote):
    assert CoListedFilter().check(_cand(s, "partOf", o, quote), quote) is None


def test_only_s1_relations_are_checked():
    q = "Infra: Cache, Search, Queue"
    assert CoListedFilter().check(_cand("Cache", "partOf", "Queue", q, origin="s0"), q) is None
    lit = Candidate(Ref("Component", label="Cache"), "title", "Queue", quote=q, origin="s1")
    assert CoListedFilter().check(lit, q) is None
