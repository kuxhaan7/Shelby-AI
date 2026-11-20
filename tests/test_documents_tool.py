"""The owner agent's document search tool."""

from unittest.mock import patch

from shelby.tools import TOOL_SCHEMAS, dispatch


def test_the_tool_is_registered_for_the_owner_agent():
    assert "search_documents" in [s["name"] for s in TOOL_SCHEMAS]


def test_it_searches_with_the_owners_full_visibility():
    calls = []

    def fake(question, visibility=None, **_):
        calls.append((question, visibility))
        return {"answer": "Cited answer. [r.pdf p.4]"}

    with patch("shelby.rag.citations.answer", fake):
        out = dispatch("search_documents", {"question": "What are the risks?"})
    assert out == "Cited answer. [r.pdf p.4]"
    assert calls == [("What are the risks?", ["public", "owner"])]


def test_an_abstention_is_passed_back_as_is():
    with patch("shelby.rag.citations.answer", return_value={"answer": "I don't have that in the loaded documents."}):
        assert dispatch("search_documents", {"question": "x y z"}).startswith("I don't have that")


def test_an_empty_question_is_refused_without_searching():
    with patch("shelby.rag.citations.answer", side_effect=AssertionError("searched")):
        assert "question" in dispatch("search_documents", {"question": "  "}).lower()


def test_a_failure_becomes_a_safe_message_not_a_crash():
    with patch("shelby.rag.citations.answer", side_effect=RuntimeError("boom")):
        out = dispatch("search_documents", {"question": "What are the risks?"})
    assert "unavailable" in out and "guess" in out and "boom" not in out
