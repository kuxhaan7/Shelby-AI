"""Step 3b of RAG: keep chunk vectors in Qdrant and search them."""

from __future__ import annotations

import atexit
import uuid

from qdrant_client import QdrantClient
from qdrant_client.models import (
    Distance,
    FieldCondition,
    Filter,
    MatchAny,
    PointStruct,
    VectorParams,
)

from .embedder import embed_query, embed_texts

QDRANT_PATH = "data/qdrant"   # Qdrant stores its files in this folder (no server needed)
COLLECTION = "shelby_docs"    # like the name of one shelf
VECTOR_SIZE = 384             # must match the embedding model's output size


_client = None  # opened once, then reused (local Qdrant allows one open handle at a time)


def get_client() -> QdrantClient:
    """Open the local Qdrant database the first time, then reuse it."""
    global _client
    if _client is None:
        _client = QdrantClient(path=QDRANT_PATH)
        atexit.register(_client.close)  # close cleanly when Python exits
    return _client


def normalize_visibility(visibility: str | list[str] | tuple[str, ...] | None) -> tuple[str, ...] | None:
    """One form for every caller: None means "no filter" (owner tooling only), otherwise a
    sorted tuple of the visibilities allowed. An empty tuple means "may see nothing"."""
    if visibility is None:
        return None
    if isinstance(visibility, str):
        return (visibility,)
    return tuple(sorted(set(visibility)))


def _visibility_filter(values: tuple[str, ...]) -> Filter:
    return Filter(must=[FieldCondition(key="visibility", match=MatchAny(any=list(values)))])


def get_all_chunks(visibility: str | list[str] | None = "public") -> list[dict]:
    """Read every stored chunk back out (used to build the keyword index)."""
    allowed = normalize_visibility(visibility)
    if allowed == ():
        return []
    query_filter = None if allowed is None else _visibility_filter(allowed)
    chunks, offset = [], None
    while True:
        points, offset = get_client().scroll(
            collection_name=COLLECTION,
            scroll_filter=query_filter,
            limit=500,
            offset=offset,
            with_payload=True,
        )
        chunks.extend(p.payload for p in points)
        if offset is None:  # no more pages
            return chunks


def build_index(chunks: list[dict], visibility: str = "public", batch_size: int = 64) -> int:
    """Embed every chunk and save it in Qdrant. Returns how many were stored.

    Rebuilding starts from an empty shelf, so running it twice never makes duplicates.
    """
    client = get_client()

    if client.collection_exists(COLLECTION):
        client.delete_collection(COLLECTION)
    client.create_collection(
        collection_name=COLLECTION,
        vectors_config=VectorParams(size=VECTOR_SIZE, distance=Distance.COSINE),
    )

    for start in range(0, len(chunks), batch_size):
        batch = chunks[start : start + batch_size]
        vectors = embed_texts([c["text"] for c in batch])
        points = [
            PointStruct(
                # Qdrant ids must be numbers or UUIDs, so we turn our readable id into a UUID
                id=str(uuid.uuid5(uuid.NAMESPACE_URL, c["id"])),
                vector=vector,
                payload={
                    "chunk_id": c["id"],
                    "text": c["text"],
                    "source": c["source"],
                    "page": c["page"],
                    "visibility": c.get("visibility", visibility),  # a chunk can carry its own
                },
            )
            for c, vector in zip(batch, vectors)
        ]
        client.upsert(collection_name=COLLECTION, points=points)

    return len(chunks)


def search(question: str, k: int = 5, visibility: str | list[str] | None = "public") -> list[dict]:
    """Find the k chunks closest in meaning to the question.

    `visibility` (one value or a list) filters INSIDE the search, so chunks of any other
    kind are never returned. Pass None to skip the filter (owner tooling only).
    """
    allowed = normalize_visibility(visibility)
    if allowed == ():
        return []
    query_filter = None if allowed is None else _visibility_filter(allowed)

    result = get_client().query_points(
        collection_name=COLLECTION,
        query=embed_query(question),
        query_filter=query_filter,
        limit=k,
    )
    return [{"score": round(p.score, 4), **p.payload} for p in result.points]


if __name__ == "__main__":
    # Build the index, then try a search: python -m shelby.rag.store
    from shelby.rag.chunker import chunk_pages
    from shelby.rag.loader import load_folder

    chunks = chunk_pages(load_folder("data/docs/public"))
    print(f"Embedding and storing {len(chunks)} chunks (this takes a few minutes)...")
    print(f"Stored {build_index(chunks)} chunks")

    question = "How does NextEra prepare its power grid for hurricanes?"
    print(f"\nQuestion: {question}\n")
    for hit in search(question, k=3):
        print(f"[{hit['score']}] {hit['source']} p.{hit['page']}")
        print(f"    {hit['text'][:160]}...\n")
