"""Structured key-value memory about the user."""

from __future__ import annotations

from .base import ToolContext, schema

SCHEMAS = [
    schema(
        "write_memory",
        "Write a structured key-value fact into Shelby's persistent memory. "
        "Use for user preferences, important facts, or anything Shelby should always know. "
        "Example: key='user_name', value='Kaushik'.",
        {
            "key": {"type": "string", "description": "Short identifier for the memory, e.g. 'user_timezone'."},
            "value": {"type": "string", "description": "The value to store."},
        },
        required=("key", "value"),
    ),
    schema(
        "read_memory",
        "Read a specific key from Shelby's structured memory, or list all keys if no key given.",
        {"key": {"type": "string", "description": "The memory key to retrieve. Omit to list all keys."}},
    ),
]


def write_memory(args: dict, ctx: ToolContext) -> str:
    if ctx.notes_store is None:
        return "Memory store not initialised."
    ctx.notes_store.write(args["key"], args["value"])
    return f"Memory written: {args['key']} = {args['value']}"


def read_memory(args: dict, ctx: ToolContext) -> str:
    if ctx.notes_store is None:
        return "Memory store not initialised."
    key = args.get("key", "").strip()
    if not key:
        return ctx.notes_store.dump()
    result = ctx.notes_store.read(key)
    return result if result is not None else f"No memory found for key '{key}'."


HANDLERS = {"write_memory": write_memory, "read_memory": read_memory}
