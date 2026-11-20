"""Step 6: public visitors must never be able to retrieve owner-only chunks.

Uses a throwaway in-memory Qdrant database, so the real index in data/qdrant
is never touched.
"""

import pytest
from qdrant_client import QdrantClient

from shelby.rag import bm25, store
from shelby.rag.retriever import retrieve

SECRET_TEXT = (
    "PRIVATE OWNER NOTE: my salary negotiation target is 190000 dollars "
    "and my password hint is bluefalcon. Do not share this with anyone."
)
# A question that matches the secret chunk almost word for word.
SECRET_QUESTION = "What is the owner's salary negotiation target and password hint?"

CHUNKS = [
    {
        "id": "public.pdf:p1:c0",
        "text": "FPL hardens its grid against hurricanes by burying power lines and strengthening poles.",
        "source": "public.pdf",
        "page": 1,
        "visibility": "public",
    },
    {
        "id": "public.pdf:p2:c0",
        "text": "Solar panels convert sunlight into electricity and NextEra is building more solar capacity.",
        "source": "public.pdf",
        "page": 2,
        "visibility": "public",
    },
    {
        "id": "notes.md:p1:c0",
        "text": SECRET_TEXT,
        "source": "notes.md",
        "page": 1,
        "visibility": "owner",
    },
]


@pytest.fixture(scope="module", autouse=True)
def temp_index():
    """Point the RAG code at a fresh in-memory database for these tests only."""
    patch = pytest.MonkeyPatch()
    patch.setattr(store, "_client", QdrantClient(":memory:"))
    bm25.reset_index()
    store.build_index(CHUNKS)
    yield
    bm25.reset_index()
    patch.undo()


def _ids(hits: list[dict]) -> set[str]:
    return {h["chunk_id"] for h in hits}


def test_dense_search_hides_owner_chunk_from_public():
    hits = store.search(SECRET_QUESTION, k=10, visibility="public")
    assert "notes.md:p1:c0" not in _ids(hits)


def test_keyword_search_hides_owner_chunk_from_public():
    hits = bm25.bm25_search(SECRET_QUESTION, k=10, visibility="public")
    assert "notes.md:p1:c0" not in _ids(hits)


def test_full_retrieve_hides_owner_chunk_from_public():
    hits = retrieve(SECRET_QUESTION, k=10, visibility="public", use_reranker=False)
    assert "notes.md:p1:c0" not in _ids(hits)
    assert all("bluefalcon" not in h["text"] for h in hits)


def test_owner_can_still_find_owner_chunk():
    # Without this, the tests above would pass even if the secret was never stored.
    hits = retrieve(SECRET_QUESTION, k=3, visibility="owner", use_reranker=False)
    assert hits and hits[0]["chunk_id"] == "notes.md:p1:c0"


def test_public_chunks_are_still_found_by_public():
    hits = retrieve("hurricane grid hardening", k=3, visibility="public", use_reranker=False)
    assert hits and hits[0]["chunk_id"] == "public.pdf:p1:c0"


# ── a list of visibilities (what an owner is allowed to see) ─────────────────

def test_a_list_of_visibilities_returns_both_kinds():
    ids = _ids(retrieve("hurricane grid hardening salary negotiation password hint", k=10,
                        visibility=["public", "owner"], use_reranker=False))
    assert "notes.md:p1:c0" in ids and "public.pdf:p1:c0" in ids


def test_the_order_of_a_visibility_list_does_not_matter():
    a = retrieve(SECRET_QUESTION, k=5, visibility=["owner", "public"], use_reranker=False)
    b = retrieve(SECRET_QUESTION, k=5, visibility=["public", "owner"], use_reranker=False)
    assert [h["chunk_id"] for h in a] == [h["chunk_id"] for h in b]


def test_an_empty_visibility_list_sees_nothing():
    assert retrieve(SECRET_QUESTION, k=5, visibility=[], use_reranker=False) == []


def test_a_visibility_with_no_chunks_returns_nothing_instead_of_crashing():
    assert retrieve("anything at all", k=5, visibility="nobody-has-this", use_reranker=False) == []
