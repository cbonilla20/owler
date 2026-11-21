"""Name rules for "is this one thing written two ways?" (decision 106)."""

import pytest

from owler.sameness import is_code, judge, key

CASES = [
    ("arq Worker", "arq Workers", "same", "spelling"),
    ("ContentBlock", "Content Blocks", "same", "spelling"),
    ("Tier-A", "A Tier", "same", "spelling"),
    ("Configuración", "Configuracion", "same", "spelling"),
    ("Criterion 1 Rules", "Criterion 3 Rules", "different", "numbers"),
    ("qwen3-vl-8b", "Qwen2.5 VL 72B", "different", "numbers"),
    ("Data Masking", "Data Unmasking", "different", "negation"),
    ("MMR", "MMR (Maximal Marginal Relevance)", "same", "alias"),
    ("MMR", "Maximal Marginal Relevance", "same", "alias"),
    ("SLA", "service level agreements (SLA)", "same", "alias"),
    ("Key Performance Indicator (KPI)", "Key Performance Indicator", "same", "alias"),
    ("Report (CSV)", "Report (PDF)", "different", "qualifier"),
    ("Tier 2 (DB)", "DB", None, None),                       # a qualifier, not another name: ask
    ("Section (footer)", "sections:", None, None),
    ("TextractEngine", "Textract", "different", "code"),
    ("utils.py", "base.py", "different", "code"),
    ("Amazon Athena", "athena", "same", "generic_word"),
    ("Billing Module", "Billing", "same", "generic_word"),
    ("Final Output", "Output", "different", "narrower"),
    ("conversation state", "conversation", "different", "narrower"),
    ("Job state", "job status", None, None),
    ("data_masker", "DataMasker", "different", "code"),
    ("{conversation_id}.json", "conversations/{id}.json", "different", "code"),
    ("embedding service", "EmbeddingService", "same", "spelling"),
    ("order_tracking", "order-tracking", "same", "spelling"),
]


@pytest.mark.parametrize(("a", "b", "verdict", "rule"), CASES)
def test_judge(a, b, verdict, rule):
    assert judge(a, b, "Component") == (verdict, rule)
    assert judge(b, a, "Component") == (verdict, rule)         # symmetric


def test_class_words_are_generic_for_their_class():
    assert judge("RFC", "RFC document", "Document") == ("same", "generic_word")
    assert judge("RFC", "RFC document", "Component") == ("different", "narrower")


def test_key_and_code():
    assert key("order_tracking") == key("Order Tracking") == key("OrderTracking")
    assert is_code("scheduler.py") and is_code("InvoiceExtractor") and is_code("src.modules.billing.config")
    assert not is_code("PostgreSQL") and not is_code("Amazon Bedrock")
