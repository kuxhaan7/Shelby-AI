"""Pick the cheaper model for easy questions, the default model for the rest.

An "easy" question is short AND the search is very sure of its top result. Everything else,
including every doubtful case, goes to the default model. Routing is OFF unless
SHELBY_ROUTING=on, because the small model's answer quality has to be measured first:

    SHELBY_ROUTING=on python -m shelby.evals.rag_eval --with-llm --check

Settings (environment):
    SHELBY_ROUTING      "on" to enable (default off)
    SHELBY_SMALL_MODEL  the cheap model (default claude-haiku-5-5)
"""

from __future__ import annotations

import os

SIMPLE_MAX_WORDS = 15    # longer questions tend to need several facts put together
STRONG_RERANK_SCORE = 6.0  # measured: answerable questions scored 4 to 10+, so 6 means "clearly found"


def choose_model(question: str, hits: list[dict]) -> str | None:
    """The model to use for this question, or None to use the default."""
    if os.getenv("SHELBY_ROUTING", "off").lower() != "on" or not hits:
        return None
    easy = len(question.split()) <= SIMPLE_MAX_WORDS and hits[0].get("rerank_score", 0.0) >= STRONG_RERANK_SCORE
    return os.getenv("SHELBY_SMALL_MODEL", "claude-haiku-5-5") if easy else None
