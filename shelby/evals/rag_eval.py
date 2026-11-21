"""Measure the document search against a set of questions whose answers were checked by hand.

Two levels, so the cheap one can run anywhere:

  retrieval (free, no API key)   Did the right page come back? Did the gate answer when it
                                 should and decline when it should?
  answers   (--with-llm)         Does the written answer contain the key fact? Does Shelby
                                 decline the questions the documents can't answer?

Run:  python -m shelby.evals.rag_eval                  retrieval only
      python -m shelby.evals.rag_eval --with-llm       also writes real answers (uses the API)
      python -m shelby.evals.rag_eval --check          exit 1 if a threshold is missed (for CI)
"""

from __future__ import annotations

import argparse
import json
import os
import statistics
import sys
import time
from datetime import datetime
from pathlib import Path

QUESTIONS_FILE = Path(__file__).with_name("rag_questions.json")

# The lowest scores we accept. Set just below the measured baseline, so a real regression
# (a worse reranker, a bad chunking change, a broken index) fails, but noise doesn't.
THRESHOLDS = {
    "recall_at_k": 0.85,        # the right page is among the top k for 85%+ of answerable questions
    "answer_gate_rate": 0.90,   # the gate lets 90%+ of answerable questions through
    # The gate stops 11 of the 12 unanswerable questions. The 12th ("NextEra's *current* stock
    # price") is on-topic enough to pass the gate, so only the answer stage can decline it
    # (see LLM_THRESHOLDS). Raise this to 1.00 if a smarter gate ever catches it.
    "decline_gate_rate": 0.90,
}
LLM_THRESHOLDS = {
    "answer_accuracy": 0.80,    # 80%+ of answerable questions get an answer containing the key fact
    "decline_accuracy": 1.00,   # every unanswerable question ends in "I don't have that"
}


def load_questions(path: Path = QUESTIONS_FILE) -> list[dict]:
    return json.loads(path.read_text())["questions"]


def hit_matches(hit: dict, expected: list[dict]) -> bool:
    """Is this chunk from a page where the answer really is?"""
    source = hit["source"].lower()
    return any(e["source"] in source and hit["page"] in e["pages"] for e in expected)


def score_retrieval(question: dict, hits: list[dict], should_abstain) -> dict:
    """How did the search do on one question? `should_abstain` is the gate under test."""
    rank = None
    if question["answerable"]:
        rank = next((i for i, h in enumerate(hits, start=1) if hit_matches(h, question["expected"])), None)
    return {
        "id": question["id"],
        "answerable": question["answerable"],
        "found": rank is not None,
        "rank": rank,
        "top_score": max((h.get("rerank_score", float("-inf")) for h in hits), default=None),
        "gate_declines": should_abstain(hits),
    }


def has_required_facts(text: str, question: dict) -> bool:
    lowered = text.lower()
    everything = all(p.lower() in lowered for p in question.get("must_include", []))
    anything = question.get("must_include_any")
    return everything and (not anything or any(p.lower() in lowered for p in anything))


def score_answer(question: dict, result: dict) -> dict:
    """Did the written answer do the right thing? Right = the key fact, or a decline."""
    if question["answerable"]:
        ok = (not result["abstained"]) and has_required_facts(result["answer"], question)
    else:
        ok = result["abstained"]
    return {
        "answer_ok": ok,
        "abstained": result["abstained"],
        "abstain_reason": result["abstain_reason"],
        "dropped_claims": result["dropped_claims"],
        "cost_usd": (result.get("llm") or {}).get("cost_usd", 0.0),
        "cache_hit": (result.get("llm") or {}).get("cache_hit", False),
    }


def _rate(rows: list[dict], key: str) -> float | None:
    return sum(1 for r in rows if r[key]) / len(rows) if rows else None


def summarize(rows: list[dict]) -> dict:
    answerable = [r for r in rows if r["answerable"]]
    unanswerable = [r for r in rows if not r["answerable"]]
    for r in answerable:
        r["reciprocal_rank"] = 1 / r["rank"] if r["rank"] else 0.0
    summary = {
        "questions": len(rows),
        "answerable": len(answerable),
        "unanswerable": len(unanswerable),
        "recall_at_k": _rate(answerable, "found"),
        "mrr": statistics.mean(r["reciprocal_rank"] for r in answerable) if answerable else None,
        "answer_gate_rate": 1 - _rate(answerable, "gate_declines") if answerable else None,
        "decline_gate_rate": _rate(unanswerable, "gate_declines"),
    }
    if rows and "answer_ok" in rows[0]:
        summary["answer_accuracy"] = _rate([r for r in answerable], "answer_ok")
        summary["decline_accuracy"] = _rate(unanswerable, "answer_ok")
        summary["dropped_claims"] = sum(r.get("dropped_claims", 0) for r in rows)
        summary["cost_usd"] = round(sum(r.get("cost_usd", 0.0) for r in rows), 5)
    latencies = sorted(r["retrieval_seconds"] for r in rows if "retrieval_seconds" in r)
    if latencies:
        summary["retrieval_seconds_p50"] = round(statistics.median(latencies), 2)
        summary["retrieval_seconds_p95"] = round(latencies[int(0.95 * (len(latencies) - 1))], 2)
    return summary


def check(summary: dict, with_llm: bool = False) -> list[str]:
    """Messages for every threshold the summary misses (empty list = pass)."""
    limits = {**THRESHOLDS, **(LLM_THRESHOLDS if with_llm else {})}
    failures = []
    for name, minimum in limits.items():
        value = summary.get(name)
        if value is None:  # a metric that wasn't measured must not pass silently
            failures.append(f"{name} was not measured (minimum {minimum:.2f})")
        elif value < minimum:
            failures.append(f"{name} = {value:.2f}, below the minimum {minimum:.2f}")
    return failures


def run(k: int = 5, with_llm: bool = False, questions: list[dict] | None = None) -> dict:
    # Imported here so the scoring functions above can be tested without loading any models.
    os.environ["SHELBY_RETRIEVAL_CACHE"] = "0"  # time the real search, not a remembered one
    from ..rag.citations import MIN_RERANK_SCORE, answer, should_abstain
    from ..rag.retriever import retrieve

    questions = questions if questions is not None else load_questions()
    rows = []
    for number, q in enumerate(questions, start=1):
        started = time.perf_counter()
        hits = retrieve(q["question"], k=k)
        row = score_retrieval(q, hits, lambda h: should_abstain(h, MIN_RERANK_SCORE))
        row["retrieval_seconds"] = round(time.perf_counter() - started, 2)
        row["question"] = q["question"]
        if with_llm:
            row.update(score_answer(q, answer(q["question"], k=k, hits=hits)))
        rows.append(row)
        print(f"  {number:>2}/{len(questions)} {q['id']} done", file=sys.stderr, flush=True)
    return {"summary": summarize(rows), "rows": rows, "k": k, "with_llm": with_llm,
            "min_rerank_score": MIN_RERANK_SCORE, "when": datetime.now().isoformat(timespec="seconds")}


def print_report(report: dict) -> None:
    rows, s = report["rows"], report["summary"]
    print(f"\n{'id':4} {'top score':>9}  {'gate':8} {'right page':>10}  question")
    for r in rows:
        gate = "declines" if r["gate_declines"] else "answers"
        found = ("rank %d" % r["rank"] if r["found"] else "MISSED") if r["answerable"] else "-"
        flag = "" if (r["gate_declines"] != r["answerable"]) and (not r["answerable"] or r["found"]) else "  <--"
        print(f"{r['id']:4} {r['top_score']:9.2f}  {gate:8} {found:>10}  {r['question'][:62]}{flag}")
    print("\nSUMMARY")
    for name, value in s.items():
        print(f"  {name:24} {value:.3f}" if isinstance(value, float) else f"  {name:24} {value}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--k", type=int, default=5, help="how many chunks the search returns (default 5)")
    parser.add_argument("--with-llm", action="store_true", help="also write answers (uses the API)")
    parser.add_argument("--check", action="store_true", help="exit 1 if a threshold is missed")
    parser.add_argument("--out", help="write the full results to this JSON file")
    args = parser.parse_args()

    report = run(k=args.k, with_llm=args.with_llm)
    print_report(report)
    if args.out:
        Path(args.out).parent.mkdir(parents=True, exist_ok=True)
        Path(args.out).write_text(json.dumps(report, indent=2))
        print(f"\nResults written to {args.out}")
    if args.check:
        failures = check(report["summary"], with_llm=args.with_llm)
        for failure in failures:
            print(f"FAIL: {failure}")
        return 1 if failures else 0
    return 0


if __name__ == "__main__":
    sys.exit(main())
