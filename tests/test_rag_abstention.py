"""Steps 7-8: the citation check and the abstention gate. No network, no API credits needed."""

import json
from unittest.mock import patch

from shelby import llm
from shelby.rag import citations
from shelby.rag.citations import (
    ABSTAIN_MESSAGE,
    answer,
    parse_answer,
    quote_is_real,
    should_abstain,
)

CHUNK = (
    "FPL is building a stronger, smarter and more resilient energy grid that has improved "
    "reliability in good weather and bad and enables faster power restoration."
)


def _hit(score: float) -> dict:
    return {
        "chunk_id": "r.pdf:p54:c0",
        "text": CHUNK,
        "source": "r.pdf",
        "page": 54,
        "rerank_score": score,
    }


def _reply(text: str, finish_reason: str = "stop", cache_hit: bool = False) -> llm.LLMResult:
    return llm.LLMResult(text=text, model="m", finish_reason=finish_reason,
                         input_tokens=10, output_tokens=5, cost_usd=0.001, cache_hit=cache_hit)


def _claims_json(*claims: dict) -> str:
    return json.dumps({"claims": list(claims)})


def _run(question: str, hits: list[dict], reply: llm.LLMResult | None):
    """Run answer() with retrieval and the model both faked. reply=None means 'must not be called'."""
    fake_llm = patch.object(
        citations.llm, "complete",
        return_value=reply,
        side_effect=None if reply else AssertionError("model was called"),
    )
    with patch.object(citations, "retrieve", return_value=hits), fake_llm:
        return answer(question)


# ── quote check ──────────────────────────────────────────────────────────────

def test_exact_quote_is_accepted():
    assert quote_is_real("more resilient energy grid", CHUNK)


def test_quote_ignores_case_and_punctuation():
    assert quote_is_real("STRONGER smarter, and MORE resilient", CHUNK)


def test_invented_quote_is_rejected():
    assert not quote_is_real("buries every power line underground by 2030", CHUNK)


def test_very_short_quote_is_rejected():
    assert not quote_is_real("energy grid", CHUNK)  # only 2 words


def test_quote_from_another_chunk_is_rejected():
    assert not quote_is_real("nuclear plants provide carbon free electricity", CHUNK)


# ── reading the model's reply ────────────────────────────────────────────────

def test_plain_json_is_parsed():
    text = _claims_json({"statement": "s", "source_number": 1, "quote": "q q q"})
    assert parse_answer(text).claims[0].source_number == 1


def test_json_inside_code_fences_or_chatter_is_parsed():
    text = "Here you go:\n```json\n" + _claims_json() + "\n```"
    assert parse_answer(text).claims == []


def test_junk_or_wrong_shape_is_none():
    assert parse_answer("I cannot answer that.") is None
    assert parse_answer('{"claims": "nope"}') is None
    assert parse_answer('{"claims": [{"statement": "x"}]}') is None  # missing fields
    assert parse_answer("") is None


# ── abstention gate ──────────────────────────────────────────────────────────

def test_no_hits_means_abstain():
    assert should_abstain([])


def test_weak_best_hit_means_abstain():
    assert should_abstain([_hit(1.2), _hit(0.4)])


def test_strong_best_hit_means_answer():
    assert not should_abstain([_hit(5.0), _hit(-2.0)])


def test_score_exactly_at_threshold_answers():
    assert not should_abstain([_hit(3.0)], min_score=3.0)


# ── answer() end to end, with retrieval and the model faked ──────────────────

def test_weak_retrieval_abstains_without_calling_the_model():
    out = _run("What is the capital of France?", [_hit(0.5)], reply=None)
    assert out["abstained"] and out["abstain_reason"] == "low_retrieval_score"
    assert out["answer"] == ABSTAIN_MESSAGE and out["citations"] == []


def test_good_claim_is_answered_with_a_citation():
    reply = _reply(_claims_json({"statement": "FPL is making its grid more resilient.",
                                 "source_number": 1, "quote": "more resilient energy grid"}))
    out = _run("How does FPL prepare for storms?", [_hit(6.0)], reply)
    assert not out["abstained"]
    assert "[r.pdf p.54]" in out["answer"]
    assert len(out["citations"]) == 1 and out["dropped_claims"] == 0
    assert out["llm"]["cache_hit"] is False


def test_claim_with_invented_quote_is_dropped_and_then_abstains():
    reply = _reply(_claims_json({"statement": "FPL buries all lines.", "source_number": 1,
                                 "quote": "buries every power line underground"}))
    out = _run("How does FPL prepare for storms?", [_hit(6.0)], reply)
    assert out["abstained"] and out["abstain_reason"] == "no_verified_claims"
    assert out["dropped_claims"] == 1


def test_one_good_and_one_bad_claim_keeps_only_the_good_one():
    reply = _reply(_claims_json(
        {"statement": "Grid is resilient.", "source_number": 1, "quote": "more resilient energy grid"},
        {"statement": "Made up.", "source_number": 1, "quote": "completely invented words here"},
    ))
    out = _run("How does FPL prepare for storms?", [_hit(6.0)], reply)
    assert not out["abstained"]
    assert len(out["citations"]) == 1 and out["dropped_claims"] == 1


def test_claim_pointing_at_a_missing_source_is_dropped():
    reply = _reply(_claims_json({"statement": "x", "source_number": 9, "quote": "more resilient energy grid"}))
    out = _run("How does FPL prepare for storms?", [_hit(6.0)], reply)
    assert out["dropped_claims"] == 1 and out["abstained"]


def test_model_returning_no_claims_abstains():
    out = _run("What is NERC CIP?", [_hit(6.0)], _reply(_claims_json()))
    assert out["abstained"] and out["abstain_reason"] == "no_verified_claims"


def test_unreadable_reply_abstains_as_bad_format():
    out = _run("q", [_hit(6.0)], _reply("Sorry, I can't produce JSON today."))
    assert out["abstained"] and out["abstain_reason"] == "bad_format"


def test_empty_or_filtered_reply_abstains_as_refused():
    assert _run("q", [_hit(6.0)], _reply(""))["abstain_reason"] == "refused"
    assert _run("q", [_hit(6.0)], _reply("x", finish_reason="content_filter"))["abstain_reason"] == "refused"
