"""Live web search via Tavily."""

from __future__ import annotations

import os

from .base import schema, stateless

SCHEMAS = [
    schema(
        "web_search",
        "Search the live web using Tavily and return relevant results. "
        "Use for current events, facts you don't know, or any real-time data.",
        {
            "query": {"type": "string", "description": "Search query."},
            "max_results": {
                "type": "integer",
                "description": "Number of results to return (default 5, max 10).",
                "default": 5,
            },
        },
        required=("query",),
    ),
]


def web_search(args: dict) -> str:
    api_key = os.getenv("TAVILY_API_KEY")
    if not api_key:
        return "TAVILY_API_KEY is not set — web search is unavailable."
    try:
        from tavily import TavilyClient

        response = TavilyClient(api_key=api_key).search(
            query=args["query"],
            max_results=min(int(args.get("max_results", 5)), 10),
            include_answer=True,
        )
        parts = []
        if response.get("answer"):
            parts.append(f"Summary: {response['answer']}\n")
        for r in response.get("results", []):
            parts.append(f"[{r.get('title', 'untitled')}]\n{r.get('url', '')}\n{r.get('content', '')}")
        return "\n\n---\n\n".join(parts) if parts else "No results found."
    except Exception as exc:
        return f"Web search error: {exc}"


HANDLERS = {"web_search": stateless(web_search)}
