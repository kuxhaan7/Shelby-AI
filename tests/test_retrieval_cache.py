"""A repeated search is answered from memory, and one role's results never reach another."""

import pytest

from shelby.rag import retriever


@pytest.fixture
def searches(monkeypatch):
    calls = []

    def fake(question, k=5, visibility="public", use_reranker=True):
        calls.append((question, k, visibility))
        return [{"chunk_id": "c1", "text": "t", "rerank_score": 5.0, "visibility": str(visibility)}]

    monkeypatch.setattr(retriever, "_search", fake)
    return calls


def test_a_repeated_question_is_searched_once(searches):
    retriever.retrieve("How many customers?")
    retriever.retrieve("How many customers?")
    assert len(searches) == 1


def test_whitespace_differences_share_an_entry(searches):
    retriever.retrieve("How many  customers? ")
    retriever.retrieve("How many customers?")
    assert len(searches) == 1


def test_different_visibility_never_shares_an_entry(searches):
    retriever.retrieve("q", visibility="public")
    retriever.retrieve("q", visibility=["public", "owner"])
    assert len(searches) == 2
    retriever.retrieve("q", visibility=["owner", "public"])   # same set, different order
    assert len(searches) == 2


def test_changing_a_returned_result_does_not_change_the_remembered_one(searches):
    first = retriever.retrieve("q")
    first[0]["text"] = "tampered"
    assert retriever.retrieve("q")[0]["text"] == "t"


def test_clearing_forgets_everything(searches):
    retriever.retrieve("q")
    retriever.clear_cache()
    retriever.retrieve("q")
    assert len(searches) == 2


def test_size_zero_turns_the_cache_off(searches, monkeypatch):
    monkeypatch.setenv("SHELBY_RETRIEVAL_CACHE", "0")
    retriever.retrieve("q")
    retriever.retrieve("q")
    assert len(searches) == 2


def test_the_oldest_entry_is_dropped_when_full(searches, monkeypatch):
    monkeypatch.setenv("SHELBY_RETRIEVAL_CACHE", "2")
    for q in ("a", "b", "c"):
        retriever.retrieve(q)
    retriever.retrieve("a")          # was evicted, so it is searched again
    assert len(searches) == 4
