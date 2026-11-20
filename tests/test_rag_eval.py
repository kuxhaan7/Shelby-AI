"""The eval's own scoring: if this is wrong, every number it reports is wrong."""

import pytest

from shelby.evals import rag_eval as ev

Q_ANS = {"id": "a", "question": "q", "answerable": True,
         "expected": [{"source": "10-k", "pages": [20]}, {"source": "sustainability", "pages": [3, 12]}],
         "must_include": ["9,400"]}
Q_NO = {"id": "u", "question": "q", "answerable": False}


def hit(source, page, score=5.0):
    return {"source": source, "page": page, "rerank_score": score}


def never(_hits):
    return False


def always(_hits):
    return True


# ── did the right page come back? ────────────────────────────────────────────

def test_a_hit_on_an_expected_page_matches_case_insensitively():
    assert ev.hit_matches(hit("Nee-10-K-2025.pdf", 20), Q_ANS["expected"])


def test_right_file_wrong_page_does_not_match():
    assert not ev.hit_matches(hit("Nee-10-k-2025.pdf", 21), Q_ANS["expected"])


def test_right_page_wrong_file_does_not_match():
    assert not ev.hit_matches(hit("nee-corporate-report-2022.pdf", 20), Q_ANS["expected"])


def test_rank_is_the_position_of_the_first_correct_chunk():
    hits = [hit("x.pdf", 1), hit("x.pdf", 2), hit("CORPORATE REPORT_SUSTAINABILITY_2023.pdf", 12)]
    row = ev.score_retrieval(Q_ANS, hits, never)
    assert row["found"] and row["rank"] == 3


def test_no_correct_chunk_is_a_miss():
    row = ev.score_retrieval(Q_ANS, [hit("x.pdf", 1)], never)
    assert not row["found"] and row["rank"] is None


def test_unanswerable_questions_have_no_rank():
    row = ev.score_retrieval(Q_NO, [hit("x.pdf", 1)], always)
    assert row["rank"] is None and row["gate_declines"]


def test_top_score_is_the_best_in_the_list():
    assert ev.score_retrieval(Q_NO, [hit("a", 1, -3.0), hit("b", 2, 1.5)], never)["top_score"] == 1.5


# ── is the written answer right? ─────────────────────────────────────────────

def _result(text, abstained=False):
    return {"answer": text, "abstained": abstained, "abstain_reason": "x" if abstained else None,
            "dropped_claims": 0, "llm": {"cost_usd": 0.01, "cache_hit": False}}


def test_answer_with_the_key_fact_is_correct():
    assert ev.score_answer(Q_ANS, _result("FPL had 9,400 employees. [p.20]"))["answer_ok"]


def test_answer_without_the_key_fact_is_wrong():
    assert not ev.score_answer(Q_ANS, _result("FPL had many employees."))["answer_ok"]


def test_declining_an_answerable_question_is_wrong():
    assert not ev.score_answer(Q_ANS, _result("I don't have that", abstained=True))["answer_ok"]


def test_declining_an_unanswerable_question_is_right():
    assert ev.score_answer(Q_NO, _result("I don't have that", abstained=True))["answer_ok"]


def test_answering_an_unanswerable_question_is_wrong():
    assert not ev.score_answer(Q_NO, _result("Paris."))["answer_ok"]


def test_required_phrases_ignore_case():
    assert ev.has_required_facts("It is JUNO BEACH.", {"must_include": ["Juno Beach"]})


def test_all_of_must_include_is_needed():
    assert not ev.has_required_facts("only one", {"must_include": ["one", "two"]})


def test_any_of_must_include_any_is_enough():
    q = {"must_include_any": ["6 million", "five"]}
    assert ev.has_required_facts("over 6 million accounts", q)
    assert not ev.has_required_facts("a lot", q)


# ── the summary and the pass/fail check ──────────────────────────────────────

def _row(answerable, found=False, rank=None, declines=False, **extra):
    return {"id": "x", "answerable": answerable, "found": found, "rank": rank,
            "gate_declines": declines, **extra}


def test_summary_rates_and_mrr():
    rows = [_row(True, True, 1), _row(True, True, 2), _row(True, False, None), _row(True, True, 4),
            _row(False, declines=True), _row(False, declines=False)]
    s = ev.summarize(rows)
    assert s["recall_at_k"] == pytest.approx(0.75)
    assert s["mrr"] == pytest.approx((1 + 0.5 + 0 + 0.25) / 4)
    assert s["decline_gate_rate"] == pytest.approx(0.5)
    assert s["answer_gate_rate"] == pytest.approx(1.0)


def test_answer_level_numbers_appear_only_when_answers_were_scored():
    assert "answer_accuracy" not in ev.summarize([_row(True, True, 1)])
    rows = [_row(True, True, 1, answer_ok=True, dropped_claims=1, cost_usd=0.02),
            _row(False, declines=True, answer_ok=False, dropped_claims=0, cost_usd=0.0)]
    s = ev.summarize(rows)
    assert s["answer_accuracy"] == 1.0 and s["decline_accuracy"] == 0.0
    assert s["dropped_claims"] == 1 and s["cost_usd"] == pytest.approx(0.02)


def test_check_passes_when_every_threshold_is_met():
    good = {"recall_at_k": 1.0, "answer_gate_rate": 1.0, "decline_gate_rate": 1.0}
    assert ev.check(good) == []


def test_check_names_every_missed_threshold():
    bad = {"recall_at_k": 0.5, "answer_gate_rate": 1.0, "decline_gate_rate": 0.8}
    failures = ev.check(bad)
    assert len(failures) == 2 and "recall_at_k" in failures[0] and "decline_gate_rate" in failures[1]


def test_check_fails_a_missing_metric_instead_of_passing_silently():
    assert ev.check({}) != []


def test_answer_thresholds_apply_only_with_llm():
    s = {"recall_at_k": 1.0, "answer_gate_rate": 1.0, "decline_gate_rate": 1.0}
    assert ev.check(s, with_llm=False) == []
    assert ev.check(s, with_llm=True) != []  # no answer metrics reported


# ── the question set itself ──────────────────────────────────────────────────

def test_question_set_is_well_formed():
    questions = ev.load_questions()
    ids = [q["id"] for q in questions]
    assert len(ids) == len(set(ids)), "duplicate question ids"
    assert sum(q["answerable"] for q in questions) >= 20
    assert sum(not q["answerable"] for q in questions) >= 10
    for q in questions:
        if q["answerable"]:
            assert q["expected"] and all(e["pages"] for e in q["expected"]), q["id"]
            assert q.get("must_include") or q.get("must_include_any"), q["id"]
        else:
            assert "expected" not in q, q["id"]
