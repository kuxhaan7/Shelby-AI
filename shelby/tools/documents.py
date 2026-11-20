"""Search the loaded documents, for the owner's agent."""

from __future__ import annotations

import logging

from .base import ToolContext, schema

log = logging.getLogger(__name__)

SCHEMAS = [
    schema(
        "search_documents",
        "Search the loaded documents (NextEra Energy's published reports and filings, plus the "
        "owner's private files). Returns an answer written only from those documents with page "
        "citations, or says the documents don't cover the question. Use it for any question "
        "about those documents, and answer only from what it returns.",
        {"question": {"type": "string", "description": "The question to answer from the documents."}},
        required=("question",),
    ),
]


def search_documents(args: dict, ctx: ToolContext) -> str:
    question = (args.get("question") or "").strip()
    if not question:
        return "Please give a question to search for."
    # Imported here so that starting Shelby doesn't load the embedding models until needed.
    from ..rag.citations import answer

    try:
        result = answer(question, visibility=list(ctx.document_visibility))
    except Exception as exc:  # a failed search must not crash the whole conversation
        log.exception("search_documents failed")
        return f"Document search is unavailable right now ({type(exc).__name__}). Don't guess an answer."
    return result["answer"]


HANDLERS = {"search_documents": search_documents}
