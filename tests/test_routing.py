"""Model routing: off by default, and the small model only for short, clearly-found questions."""

import pytest

from shelby.routing import choose_model

STRONG = [{"rerank_score": 8.0}]
WEAK = [{"rerank_score": 4.2}]
SHORT = "How many employees does FPL have?"
LONG = " ".join(["word"] * 20)


def test_routing_is_off_by_default(monkeypatch):
    monkeypatch.delenv("SHELBY_ROUTING", raising=False)
    assert choose_model(SHORT, STRONG) is None


@pytest.mark.parametrize("question, hits, small", [
    (SHORT, STRONG, True),
    (LONG, STRONG, False),     # long: may need several facts
    (SHORT, WEAK, False),      # the search wasn't sure
    (SHORT, [], False),
])
def test_when_on_only_easy_questions_get_the_small_model(monkeypatch, question, hits, small):
    monkeypatch.setenv("SHELBY_ROUTING", "on")
    assert (choose_model(question, hits) == "claude-haiku-5-5") is small
    if not small:
        assert choose_model(question, hits) is None


def test_the_small_model_can_be_chosen(monkeypatch):
    monkeypatch.setenv("SHELBY_ROUTING", "on")
    monkeypatch.setenv("SHELBY_SMALL_MODEL", "claude-haiku-9")
    assert choose_model(SHORT, STRONG) == "claude-haiku-9"
