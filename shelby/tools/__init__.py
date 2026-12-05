"""Shelby's tools for Claude function calling.

Each module in this package owns one group of tools and exposes:
  SCHEMAS   the Anthropic tool definitions
  HANDLERS  {tool name: fn(args, ctx) -> str}

This file merges them into TOOL_SCHEMAS and dispatch(). Tools found at run time (MCP
servers, see shelby/mcp_client.py) join through register_external() and get the same checks.
"""

from __future__ import annotations

from ..api.rbac import OWNER_USER, Permission, User, visibilities_for
from . import basic, data_quality, documents, files, memory, schedule, skills, web
from .base import Handler, ToolContext

_MODULES = (basic, web, documents, memory, skills, files, data_quality, schedule)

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
    "inspect_dataset": Permission.RUN_DATA_QUALITY,
    "repair_dataset": Permission.RUN_DATA_QUALITY,
    "data_quality_demo": Permission.RUN_DATA_QUALITY,
    "check_schema_drift": Permission.RUN_DATA_QUALITY,
    "list_schema_baselines": Permission.RUN_DATA_QUALITY,
    "reset_schema_baseline": Permission.RUN_DATA_QUALITY,
    "schedule_task": Permission.SCHEDULE_TASKS,
    "list_tasks": Permission.SCHEDULE_TASKS,
    "cancel_task": Permission.SCHEDULE_TASKS,
}

# Fail at import, not mid-conversation, if a schema and its handler drift apart.
_schema_names = [s["name"] for s in TOOL_SCHEMAS]
assert len(_schema_names) == len(set(_schema_names)), "duplicate tool name"
assert set(_schema_names) == set(_HANDLERS), "tool schemas and handlers don't match"
assert set(_schema_names) == set(TOOL_PERMISSIONS), "every tool needs an entry in TOOL_PERMISSIONS"


# Tools added at run time: name -> (schema, handler, permission).
_external: dict[str, tuple[dict, Handler, Permission]] = {}


def register_external(
    tool_schema: dict, handler: Handler, permission: Permission, *, replace: bool = False,
) -> None:
    """Add a tool found at run time. It must name the permission it needs, and it can never
    replace a built-in tool. It replaces an earlier run-time tool of the same name only with
    replace=True (for a tool re-registered when its backing store is reopened)."""
    name = tool_schema["name"]
    if name in _HANDLERS or (name in _external and not replace):
        raise ValueError(f"tool {name!r} already exists")
    if not isinstance(permission, Permission):
        raise TypeError("an external tool needs a Permission")
    _external[name] = (tool_schema, handler, permission)


def clear_external() -> None:
    _external.clear()


def _permission(name: str) -> Permission | None:
    return TOOL_PERMISSIONS.get(name) or (_external[name][2] if name in _external else None)


def schemas_for(user: User) -> list[dict]:
    """Only the tools this user is allowed to use, so the model is never offered the others."""
    every = TOOL_SCHEMAS + [schema for schema, _, _ in _external.values()]
    return [s for s in every if user.can(_permission(s["name"]))]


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
    handler = _HANDLERS.get(tool_name) or (_external[tool_name][1] if tool_name in _external else None)
    if handler is None:
        return f"Unknown tool: {tool_name}"
    if not user.can(_permission(tool_name)):
        return f"Permission denied: you can't use {tool_name}."
    ctx = ToolContext(
        notes_store=notes_store,
        skill_registry=skill_registry,
        outbox=outbox,
        document_visibility=tuple(visibilities_for(user)),
    )
    return handler(tool_input, ctx)
