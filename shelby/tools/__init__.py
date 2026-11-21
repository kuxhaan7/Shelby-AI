"""Shelby's tools for Claude function calling.

Each module in this package owns one group of tools and exposes:
  SCHEMAS   the Anthropic tool definitions
  HANDLERS  {tool name: fn(args, ctx) -> str}

This file merges them into TOOL_SCHEMAS and dispatch().
"""

from __future__ import annotations

from ..api.rbac import OWNER_USER, Permission, User, visibilities_for
from . import basic, documents, files, memory, skills, web
from .base import Handler, ToolContext

_MODULES = (basic, web, documents, memory, skills, files)

TOOL_SCHEMAS: list[dict] = [s for m in _MODULES for s in m.SCHEMAS]
_HANDLERS: dict[str, Handler] = {name: h for m in _MODULES for name, h in m.HANDLERS.items()}

# The permission a caller needs for each tool. A tool missing from this table is refused
# for everyone (deny by default), and the check below fails at import if one is forgotten.
TOOL_PERMISSIONS: dict[str, Permission] = {
    "get_current_time": Permission.CHAT,
    "calculate": Permission.CHAT,
    "web_search": Permission.USE_WEB_SEARCH,
    "search_documents": Permission.SEARCH_PUBLIC_DOCS,
    "read_memory": Permission.MANAGE_MEMORY,
    "write_memory": Permission.MANAGE_MEMORY,
    "learn_skill": Permission.USE_SKILLS,
    "run_skill": Permission.USE_SKILLS,
    "list_skills": Permission.USE_SKILLS,
    "send_file": Permission.SEND_FILES,
}

# Fail at import, not mid-conversation, if a schema and its handler drift apart.
_schema_names = [s["name"] for s in TOOL_SCHEMAS]
assert len(_schema_names) == len(set(_schema_names)), "duplicate tool name"
assert set(_schema_names) == set(_HANDLERS), "tool schemas and handlers don't match"
assert set(_schema_names) == set(TOOL_PERMISSIONS), "every tool needs an entry in TOOL_PERMISSIONS"


def schemas_for(user: User) -> list[dict]:
    """Only the tools this user is allowed to use, so the model is never offered the others."""
    return [s for s in TOOL_SCHEMAS if user.can(TOOL_PERMISSIONS[s["name"]])]


def dispatch(
    tool_name: str,
    tool_input: dict,
    notes_store=None,
    skill_registry=None,
    outbox=None,
    user: User = OWNER_USER,
) -> str:
    """Run a tool for `user` (the owner unless the caller says otherwise). The check happens
    here, not only in schemas_for(), because the model can ask for a tool it wasn't offered."""
    handler = _HANDLERS.get(tool_name)
    if handler is None:
        return f"Unknown tool: {tool_name}"
    if not user.can(TOOL_PERMISSIONS[tool_name]):
        return f"Permission denied: you can't use {tool_name}."
    ctx = ToolContext(
        notes_store=notes_store,
        skill_registry=skill_registry,
        outbox=outbox,
        document_visibility=tuple(visibilities_for(user)),
    )
    return handler(tool_input, ctx)
