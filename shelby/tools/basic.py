"""Basic utilities: current time and safe arithmetic."""

from __future__ import annotations

import ast
import math
import operator
from datetime import datetime, timezone

from .base import schema, stateless

SCHEMAS = [
    schema("get_current_time", "Return the current UTC date and time."),
    schema(
        "calculate",
        "Evaluate a safe mathematical expression and return the result.",
        {
            "expression": {
                "type": "string",
                "description": "A math expression, e.g. '2**10' or 'math.sqrt(144)'.",
            }
        },
        required=("expression",),
    ),
]

# math.* functions and constants (sqrt, pi, ...) plus a few builtins.
_NAMES = {k: getattr(math, k) for k in dir(math) if not k.startswith("_")}
_NAMES.update(abs=abs, round=round, min=min, max=max)

_BINARY = {
    ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul,
    ast.Div: operator.truediv, ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod, ast.Pow: operator.pow,
}
_UNARY = {ast.UAdd: operator.pos, ast.USub: operator.neg}
_MAX_EXPONENT = 10_000  # stops '9**9**9' from hanging the process


def _name(node: ast.AST):
    """Resolve `sqrt` or `math.sqrt` to an allowed value; reject anything else."""
    if isinstance(node, ast.Name) and node.id in _NAMES:
        return _NAMES[node.id]
    if (
        isinstance(node, ast.Attribute)
        and isinstance(node.value, ast.Name)
        and node.value.id == "math"
        and node.attr in _NAMES
    ):
        return _NAMES[node.attr]
    raise ValueError("unsupported expression")


def _eval(node: ast.AST):
    if isinstance(node, ast.Constant) and type(node.value) in (int, float):
        return node.value
    if isinstance(node, ast.BinOp) and type(node.op) in _BINARY:
        left, right = _eval(node.left), _eval(node.right)
        if isinstance(node.op, ast.Pow) and abs(right) > _MAX_EXPONENT:
            raise ValueError("exponent too large")
        return _BINARY[type(node.op)](left, right)
    if isinstance(node, ast.UnaryOp) and type(node.op) in _UNARY:
        return _UNARY[type(node.op)](_eval(node.operand))
    if isinstance(node, ast.Call) and not node.keywords:
        fn = _name(node.func)
        if not callable(fn):
            raise ValueError("unsupported expression")
        return fn(*[_eval(a) for a in node.args])
    return _name(node)


def get_current_time(_: dict) -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")


def calculate(args: dict) -> str:
    try:
        return str(_eval(ast.parse(args["expression"].strip(), mode="eval").body))
    except Exception as exc:
        return f"Error: {exc}"


HANDLERS = {
    "get_current_time": stateless(get_current_time),
    "calculate": stateless(calculate),
}
