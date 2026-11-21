"""Add documents to Shelby: read PDFs, cut them into chunks, embed them, and index them.

The folder a document sits in decides who may see it:

    data/docs/public/   anyone, including anonymous website visitors
    data/docs/owner/    the owner only

Run it with:  python -m shelby.rag.ingest            (reads data/docs)
              python -m shelby.rag.ingest some/dir   (reads some/dir/public and some/dir/owner)

It rebuilds the index from scratch each time, so running it twice never makes duplicates.
"""

from __future__ import annotations

import logging
import sys
from pathlib import Path

from .chunker import chunk_pages
from .loader import load_folder

log = logging.getLogger(__name__)

DEFAULT_ROOT = "data/docs"
VISIBILITIES = ("public", "owner")  # the folder names under the root, and the tags they get


def collect_chunks(root: str | Path = DEFAULT_ROOT) -> list[dict]:
    """Read every PDF under root/<visibility>/ and return chunks tagged with that visibility."""
    root = Path(root)
    chunks: list[dict] = []
    for visibility in VISIBILITIES:
        folder = root / visibility
        if not folder.is_dir():
            continue
        for chunk in chunk_pages(load_folder(folder)):
            chunks.append({**chunk, "visibility": visibility})

    # Two files with the same name (one public, one owner) would overwrite each other.
    seen: set[str] = set()
    for chunk in chunks:
        if chunk["id"] in seen:
            raise ValueError(
                f"Duplicate chunk id {chunk['id']!r}: the same file name appears more than once. "
                "Rename one of the files."
            )
        seen.add(chunk["id"])
    return chunks


def ingest(root: str | Path = DEFAULT_ROOT) -> dict[str, int]:
    """Rebuild the search index from the documents under root. Returns chunk counts by visibility."""
    # Imported here so that collect_chunks() can be used (and tested) without loading the models.
    from .. import llm
    from . import bm25, retriever, store

    chunks = collect_chunks(root)
    if not chunks:
        raise ValueError(f"No PDFs found under {Path(root)}/public or {Path(root)}/owner.")

    store.build_index(chunks)
    bm25.reset_index()   # the keyword index was built from the old documents
    retriever.clear_cache()  # remembered searches were run against the old documents
    llm.clear_cache()    # cached answers were written from the old documents

    counts = {v: sum(1 for c in chunks if c["visibility"] == v) for v in VISIBILITIES}
    log.info("Indexed %d chunks: %s", len(chunks), counts)
    return counts


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    folder = sys.argv[1] if len(sys.argv) > 1 else DEFAULT_ROOT
    print(f"Reading documents from {folder} (this takes a few minutes)...")
    result = ingest(folder)
    print(f"Done. Chunks indexed: {result}")
