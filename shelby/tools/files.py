"""Deliver a file Shelby produced to the user."""

from __future__ import annotations

from .base import ToolContext, data_file, schema

SCHEMAS = [
    schema(
        "send_file",
        "Deliver a file that exists on disk to the user (a download link on the website, "
        "a document on Telegram; the website can only offer files in the outbox). "
        "Use this whenever the user asks for a file — e.g. a file you generated. "
        "Pass the exact path. Files must live under Shelby's data directory.",
        {"path": {"type": "string", "description": "Path to the file to send."}},
        required=("path",),
    ),
]

_MAX_SEND_BYTES = 45 * 1024 * 1024


def send_file(args: dict, ctx: ToolContext) -> str:
    p = data_file(args.get("path"))
    if isinstance(p, str):
        return p
    size = p.stat().st_size
    if size > _MAX_SEND_BYTES:
        return f"'{p.name}' is {size // (1024 * 1024)}MB — too large to send (limit ~45MB)."
    if ctx.outbox is None:
        return f"'{p.name}' is ready at {p}, but no delivery channel is available right now."
    ctx.outbox.append(str(p))
    return f"✅ Queued '{p.name}' ({size:,} bytes) for delivery to the user."


HANDLERS = {"send_file": send_file}
