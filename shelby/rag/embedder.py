"""Step 3a of RAG: turn text into vectors (lists of numbers that capture meaning)."""

from __future__ import annotations

from sentence_transformers import SentenceTransformer


MODEL_NAME = "BAAI/bge-small-en-v1.5"

# BGE models search best when a *question* starts with this sentence.
# Chunks (the documents) do NOT get this prefix.
QUERY_PREFIX = "Represent this sentence for searching relevant passages: "

_model = None  # the model is loaded once, then kept here


def get_model() -> SentenceTransformer:
    """Load the model the first time, then reuse it (loading takes seconds)."""
    global _model
    if _model is None:
        _model = SentenceTransformer(MODEL_NAME)
    return _model


def embed_texts(texts: list[str]) -> list[list[float]]:
    """Turn many chunks of text into vectors (used when building the index)."""
    vectors = get_model().encode(texts, normalize_embeddings=True)
    return vectors.tolist()


def embed_query(question: str) -> list[float]:
    """Turn one question into a vector (used when searching)."""
    vector = get_model().encode(QUERY_PREFIX + question, normalize_embeddings=True)
    return vector.tolist()


if __name__ == "__main__":
    # Quick test: python -m shelby.rag.embedder
    sentences = [
        "The hurricane damaged power lines across the coast.",
        "Storm winds knocked out electricity to thousands of homes.",
        "Solar panels convert sunlight into electricity.",
    ]
    vectors = embed_texts(sentences)
    print(f"Each vector has {len(vectors[0])} numbers")

    def similarity(a: list[float], b: list[float]) -> float:
        return sum(x * y for x, y in zip(a, b))

    print(f"storm  vs storm : {similarity(vectors[0], vectors[1]):.3f}")
    print(f"storm  vs solar : {similarity(vectors[0], vectors[2]):.3f}")
    print(f"storm2 vs solar : {similarity(vectors[1], vectors[2]):.3f}")
