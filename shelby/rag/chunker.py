"""Step 2 of RAG: cut pages into small, overlapping chunks ("index cards")."""

from __future__ import annotations

CHUNK_WORDS = 120   # how many words in one chunk
OVERLAP_WORDS = 50  # how many words a chunk shares with the one before it
MIN_WORDS = 20      # skip tiny chunks (covers, page numbers, stray headers)


def chunk_page(page: dict, size: int = CHUNK_WORDS, overlap: int = OVERLAP_WORDS) -> list[dict]:
    """Split one page into overlapping chunks of ~`size` words.

    Each chunk keeps its source and page, so citations stay possible later.
    """
    if overlap >= size:
        raise ValueError("overlap must be smaller than size")

    words = page["text"].split()
    step = size - overlap  # how far we slide the window each time

    chunks = []
    for start in range(0, len(words), step):
        piece = words[start : start + size]
        if len(piece) < MIN_WORDS:
            break
        chunks.append(
            {
                "id": f"{page['source']}:p{page['page']}:c{len(chunks)}",
                "text": " ".join(piece),
                "source": page["source"],
                "page": page["page"],
            }
        )
        if start + size >= len(words):  # window already reached the end
            break
    return chunks


def chunk_pages(pages: list[dict], **kwargs) -> list[dict]:
    """Chunk every page in a list."""
    chunks = []
    for page in pages:
        chunks.extend(chunk_page(page, **kwargs))
    return chunks


if __name__ == "__main__":
    # Quick test: python -m shelby.rag.chunker
    from shelby.rag.loader import load_folder

    pages = load_folder("data/docs/public")
    chunks = chunk_pages(pages)
    sizes = [len(c["text"].split()) for c in chunks]
    print(f"{len(pages)} pages -> {len(chunks)} chunks")
    print(f"words per chunk: min {min(sizes)}, max {max(sizes)}, avg {sum(sizes) // len(sizes)}")

    # Show the overlap on a page that produced 2+ chunks
    for a, b in zip(chunks, chunks[1:]):
        if a["source"] == b["source"] and a["page"] == b["page"]:
            print(f"\n{a['id']} ends with:  ...{' '.join(a['text'].split()[-8:])}")
            print(f"{b['id']} starts with: {' '.join(b['text'].split()[:8])}...")
            break
