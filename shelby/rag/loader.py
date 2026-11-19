"""Step 1 : PDFs into a list of pages (text + citations)."""

from __future__ import annotations

from pathlib import Path

from pypdf import PdfReader


def load_pdf(path: str | Path) -> list[dict]:
    """Read one PDF and return one dict per non-empty page.

    Each dict looks like: {"text": "...", "source": "report.pdf", "page": 14}
    Page numbers start at 1 (the way people count).
    """
    path = Path(path)
    reader = PdfReader(path)

    pages = []
    for number, page in enumerate(reader.pages, start=1):
        text = (page.extract_text() or "").strip()
        if not text:  # scanned or blank page: nothing to search
            continue
        pages.append({"text": text, "source": path.name, "page": number})
    return pages


def load_folder(folder: str | Path) -> list[dict]:
    """Load every PDF in a folder into one flat list of pages."""
    pages = []
    for pdf in sorted(Path(folder).glob("*.pdf")):
        pages.extend(load_pdf(pdf))
    return pages


if __name__ == "__main__":
    # Quick test: python -m shelby.rag.loader
    docs = load_folder("data/docs/public")
    print(f"Loaded {len(docs)} pages")
    for name in sorted({d["source"] for d in docs}):
        count = sum(1 for d in docs if d["source"] == name)
        print(f"  {name}: {count} pages")
    first = docs[0]
    print(f"\nFirst page ({first['source']}, p.{first['page']}):")
    print(first["text"][:200])
