"""Step 4a of RAG: keyword search (BM25) - finds chunks by their exact words."""

from __future__ import annotations

import re

from rank_bm25 import BM25Okapi

from .store import get_all_chunks, normalize_visibility

_WORD_RE = re.compile(r"[a-z0-9]+")

# One keyword index per visibility ("public", "owner", ...), built once and kept.
_indexes: dict[tuple[str, ...] | None, tuple[BM25Okapi | None, list[dict]]] = {}


def tokenize(text: str) -> list[str]:
    """Lowercase the text and cut it into words and numbers: 'NERC CIP-007' -> ['nerc','cip','007']."""
    return _WORD_RE.findall(text.lower())


def _get_index(visibility) -> tuple[BM25Okapi | None, list[dict]]:
    """Build the keyword index the first time, then reuse it. One index per visibility set."""
    key = normalize_visibility(visibility)
    if key not in _indexes:
        chunks = get_all_chunks(key)  # only chunks this visitor may see
        # BM25 cannot be built from nothing (e.g. an owner who has no private documents yet).
        bm25 = BM25Okapi([tokenize(c["text"]) for c in chunks]) if chunks else None
        _indexes[key] = (bm25, chunks)
    return _indexes[key]


def reset_index() -> None:
    """Forget the cached keyword indexes (call after rebuilding the Qdrant index)."""
    _indexes.clear()


def bm25_search(question: str, k: int = 5, visibility: str | list[str] | None = "public") -> list[dict]:
    """Find the k chunks that best match the question's exact words."""
    bm25, chunks = _get_index(visibility)
    if bm25 is None:
        return []
    scores = bm25.get_scores(tokenize(question))

    # Pair each chunk with its score, best first, and drop chunks with no word match at all.
    ranked = sorted(zip(scores, chunks), key=lambda pair: pair[0], reverse=True)
    return [
        {"score": round(float(score), 4), **chunk}
        for score, chunk in ranked[:k]
        if score > 0
    ]


if __name__ == "__main__":
    # Quick test: python -m shelby.rag.bm25
    for question in ["What is NERC CIP?", "hurricane storm hardening"]:
        print(f"\nQuestion: {question}")
        for hit in bm25_search(question, k=3):
            print(f"  [{hit['score']}] {hit['source']} p.{hit['page']} | {hit['text'][:100]}")
