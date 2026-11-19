"""Deliver a file Shelby produced to the user."""

from __future__ import annotations

from pathlib import Path

from ..paths import DATA_DIR
from .base import ToolContext, schema

SCHEMAS = [
    schema(
        "send_file",
        "Deliver a file that exists on disk to the user (sent to you as a Telegram document). "
        "Use this whenever the user asks for a file — e.g. a file you generated. "
        "Pass the exact path. Files must live under Shelby's data directory.",
        {"path": {"type": "string", "description": "Path to the file to send."}},
        required=("path",),
    ),
]

_MAX_SEND_BYTES = 45 * 1024 * 1024


def send_file(args: dict, ctx: ToolContext) -> str:
    raw = (args.get("path") or "").strip()
    if not raw:
        return "No path provided."
    p = Path(raw)
    if not p.is_file():
        return f"No file found at {raw}."
    # Security: only deliver files under Shelby's own data directory.
    try:
        p.resolve().relative_to(DATA_DIR.resolve())
    except ValueError:
        return f"Refusing to send {raw}: outside the data directory."
    size = p.stat().st_size
    if size > _MAX_SEND_BYTES:
        return f"'{p.name}' is {size // (1024 * 1024)}MB — too large to send (limit ~45MB)."
    if ctx.outbox is None:
        return f"'{p.name}' is ready at {raw}, but no delivery channel is available right now."
    ctx.outbox.append(str(p.resolve()))
    return f"✅ Queued '{p.name}' ({size:,} bytes) for delivery to the user."


HANDLERS = {"send_file": send_file}
