"""Steps 4b + 5 of RAG: ask both searches, merge with RRF, rerank, return the top-k."""

from __future__ import annotations

import copy
import os
import threading
from collections import OrderedDict

from .bm25 import bm25_search
from .reranker import rerank
from .store import normalize_visibility, search as dense_search

RRF_K = 60        # standard RRF constant: bigger = ranks matter less
CANDIDATES = 20   # how many results to take from EACH search before merging

# Remembers the results of recent searches, so a repeated question skips the embedder, both
# searches and the reranker (about 0.8 s). The key includes who may see what, so one role's
# results are never served to another. Emptied whenever documents are re-ingested.
# SHELBY_RETRIEVAL_CACHE=0 turns it off.
_cache: OrderedDict[tuple, list[dict]] = OrderedDict()
_cache_lock = threading.Lock()


def _cache_size() -> int:
    return int(os.getenv("SHELBY_RETRIEVAL_CACHE", "256"))


def clear_cache() -> None:
    with _cache_lock:
        _cache.clear()


def rrf_merge(*ranked_lists: list[dict], rrf_k: int = RRF_K) -> list[dict]:
    """Merge several ranked lists into one using Reciprocal Rank Fusion.

    Every chunk earns 1 / (rrf_k + rank) points from each list it appears in
    (rank 1 = best). Points add up, so a chunk that is high in BOTH lists wins.
    We use ranks, not scores, because the two searches score on different scales.
    """
    points: dict[str, float] = {}
    chunks: dict[str, dict] = {}

    for ranked in ranked_lists:
        for rank, hit in enumerate(ranked, start=1):
            cid = hit["chunk_id"]
            points[cid] = points.get(cid, 0.0) + 1.0 / (rrf_k + rank)
            chunks.setdefault(cid, hit)  # remember the chunk's text and labels

    best_first = sorted(points, key=points.get, reverse=True)
    return [{**chunks[cid], "rrf_score": round(points[cid], 5)} for cid in best_first]


def retrieve(
    question: str,
    k: int = 5,
    visibility: str | list[str] | None = "public",
    use_reranker: bool = True,
) -> list[dict]:
    """Full pipeline: dense + BM25 -> RRF merge -> rerank -> top k (repeat searches come from memory)."""
    size = _cache_size()
    key = (" ".join(question.split()), k, normalize_visibility(visibility), use_reranker)
    if size > 0:
        with _cache_lock:
            if key in _cache:
                _cache.move_to_end(key)
                return copy.deepcopy(_cache[key])

    hits = _search(question, k, visibility, use_reranker)
    if size > 0:
        with _cache_lock:
            _cache[key] = copy.deepcopy(hits)
            while len(_cache) > size:
                _cache.popitem(last=False)
    return hits


def _search(question: str, k: int, visibility, use_reranker: bool) -> list[dict]:
    dense_hits = dense_search(question, k=CANDIDATES, visibility=visibility)
    keyword_hits = bm25_search(question, k=CANDIDATES, visibility=visibility)
    candidates = rrf_merge(dense_hits, keyword_hits)[:CANDIDATES]

    if use_reranker:
        return rerank(question, candidates, top_n=k)
    return candidates[:k]


if __name__ == "__main__":
    # Quick test: python -m shelby.rag.retriever
    for question in [
        "What is NERC CIP?",
        "How does NextEra prepare its power grid for hurricanes?",
    ]:
        print(f"\nQuestion: {question}")
        print(" before reranking (RRF order):")
        for hit in retrieve(question, k=5, use_reranker=False):
            print(f"  [{hit['rrf_score']}] {hit['source']} p.{hit['page']} | {hit['text'][:90]}")
        print(" after reranking:")
        for hit in retrieve(question, k=5):
            print(f"  [{hit['rerank_score']}] {hit['source']} p.{hit['page']} | {hit['text'][:90]}")
