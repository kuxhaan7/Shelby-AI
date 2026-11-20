"""Shelby's tools for Claude function calling.

Each module in this package owns one group of tools and exposes:
  SCHEMAS   the Anthropic tool definitions
  HANDLERS  {tool name: fn(args, ctx) -> str}

This file merges them into TOOL_SCHEMAS and dispatch().
"""

from __future__ import annotations

from . import basic, documents, files, memory, skills, web
from .base import Handler, ToolContext

_MODULES = (basic, web, documents, memory, skills, files)

TOOL_SCHEMAS: list[dict] = [s for m in _MODULES for s in m.SCHEMAS]
_HANDLERS: dict[str, Handler] = {name: h for m in _MODULES for name, h in m.HANDLERS.items()}

# Fail at import, not mid-conversation, if a schema and its handler drift apart.
_schema_names = [s["name"] for s in TOOL_SCHEMAS]
assert len(_schema_names) == len(set(_schema_names)), "duplicate tool name"
assert set(_schema_names) == set(_HANDLERS), "tool schemas and handlers don't match"


def dispatch(
    tool_name: str,
    tool_input: dict,
    notes_store=None,
    skill_registry=None,
    outbox=None,
) -> str:
    handler = _HANDLERS.get(tool_name)
    if handler is None:
        return f"Unknown tool: {tool_name}"
    ctx = ToolContext(
        notes_store=notes_store,
        skill_registry=skill_registry,
        outbox=outbox,
    )
    return handler(tool_input, ctx)
