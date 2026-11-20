"""Shared plumbing for tool modules: the runtime context, a schema helper, handler typing."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any


@dataclass
class ToolContext:
    """Per-call dependencies a tool may need. Tools that need none ignore it."""

    notes_store: Any = None
    skill_registry: Any = None
    outbox: list[str] | None = None  # file paths queued for delivery to the user
    # Which documents the search tool may read. Tools only ever run for the owner's agent
    # (the website chat has no tools), so this is the owner's full set.
    document_visibility: tuple[str, ...] = ("public", "owner")


Handler = Callable[[dict, ToolContext], str]


def schema(
    name: str,
    description: str,
    properties: dict[str, dict] | None = None,
    required: tuple[str, ...] = (),
) -> dict:
    """Build an Anthropic tool definition."""
    return {
        "name": name,
        "description": description,
        "input_schema": {
            "type": "object",
            "properties": properties or {},
            "required": list(required),
        },
    }


def stateless(fn: Callable[[dict], str]) -> Handler:
    """Adapt a one-argument tool function to the (args, ctx) handler shape."""
    return lambda args, _ctx: fn(args)
