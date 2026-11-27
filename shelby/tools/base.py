"""Shared plumbing for tool modules: the runtime context, a schema helper, handler typing."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .. import paths


@dataclass
class ToolContext:
    """Per-call dependencies a tool may need. Tools that need none ignore it."""

    notes_store: Any = None
    skill_registry: Any = None
    outbox: list[str] | None = None  # file paths queued for delivery to the user
    # Which documents the search tool may read; dispatch() sets it from the caller's role.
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


def data_file(raw: str | None) -> Path | str:
    """The file at `raw`, or an error message. Tools only touch files inside Shelby's data
    directory, so a model (or a prompt hidden in a document) can't read or send anything
    else on the machine. A relative path may start from the working directory
    ('data/outbox/x.csv') or from the data directory ('outbox/x.csv')."""
    raw = (raw or "").strip()
    if not raw:
        return "No path provided."
    root = paths.DATA_DIR.resolve()
    p = Path(raw)
    if not p.is_absolute() and not p.exists():
        p = root / p
    p = p.resolve()  # also follows symlinks, so a link can't point outside
    if not p.is_relative_to(root):
        return f"Refusing {raw}: outside the data directory."
    if not p.is_file():
        return f"No file found at {raw}."
    return p


def stateless(fn: Callable[[dict], str]) -> Handler:
    """Adapt a one-argument tool function to the (args, ctx) handler shape."""
    return lambda args, _ctx: fn(args)
