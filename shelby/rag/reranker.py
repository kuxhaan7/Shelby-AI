"""Step 5 of RAG: a second expert that re-sorts the candidate chunks."""

from __future__ import annotations

from sentence_transformers import CrossEncoder

RERANK_MODEL = "cross-encoder/ms-marco-MiniLM-L-6-v2"  # small and fast on a CPU

_model = None  # loaded once, then reused


def get_reranker() -> CrossEncoder:
    """Load the reranker the first time, then reuse it."""
    global _model
    if _model is None:
        _model = CrossEncoder(RERANK_MODEL)
    return _model


def rerank(question: str, hits: list[dict], top_n: int = 5) -> list[dict]:
    """Re-sort chunks by how well each one answers the question.

    The earlier searches looked at the question and each chunk separately.
    The reranker reads the question and a chunk TOGETHER, so it is much more
    accurate (but too slow to run on every chunk, which is why it only sees
    the best candidates).
    """
    if not hits:
        return []

    pairs = [(question, hit["text"]) for hit in hits]
    scores = get_reranker().predict(pairs)

    rescored = [
        {**hit, "rerank_score": round(float(score), 4)}
        for hit, score in zip(hits, scores)
    ]
    rescored.sort(key=lambda hit: hit["rerank_score"], reverse=True)
    return rescored[:top_n]
