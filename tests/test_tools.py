"""Unit tests for shelby.tools — no API key needed."""

from types import SimpleNamespace

import pytest

from shelby.tools import TOOL_SCHEMAS, _HANDLERS, dispatch
from shelby.tools.basic import calculate, get_current_time


# ── basic ────────────────────────────────────────────────────────────────────

def test_get_current_time():
    result = get_current_time({})
    assert "UTC" in result
    assert len(result) > 10


def test_calculate_basic():
    assert calculate({"expression": "2 + 2"}) == "4"
    assert calculate({"expression": "2 ** 10"}) == "1024"
    assert calculate({"expression": "-(3 - 5) * 4"}) == "8"


def test_calculate_math_functions():
    assert calculate({"expression": "sqrt(144)"}) == "12.0"
    assert calculate({"expression": "math.sqrt(144)"}) == "12.0"
    assert calculate({"expression": "round(pi, 2)"}) == "3.14"


@pytest.mark.parametrize("expr", [
    "import os",
    "__import__('os').system('echo hi')",
    "().__class__.__bases__",
    "open('/etc/passwd')",
    "[x for x in range(3)]",
    "'a' * 3",
    "True",
    "9 ** 9 ** 9",
])
def test_calculate_rejects_unsafe_or_unsupported(expr):
    assert calculate({"expression": expr}).startswith("Error")


def test_calculate_division_by_zero():
    assert "Error" in calculate({"expression": "1/0"})


# ── dispatch / registry ──────────────────────────────────────────────────────

def test_every_schema_has_a_handler():
    names = [s["name"] for s in TOOL_SCHEMAS]
    assert len(names) == len(set(names))
    assert set(names) == set(_HANDLERS)


def test_schemas_are_well_formed():
    for s in TOOL_SCHEMAS:
        assert s["description"], s["name"]
        assert s["input_schema"]["type"] == "object"
        props = s["input_schema"]["properties"]
        assert set(s["input_schema"]["required"]) <= set(props), s["name"]


def test_dispatch_unknown_tool():
    assert "Unknown tool" in dispatch("nonexistent_tool", {})


def test_dispatch_get_current_time():
    assert "UTC" in dispatch("get_current_time", {})


def test_dispatch_calculate():
    assert dispatch("calculate", {"expression": "3 * 7"}) == "21"


# ── stateful tools ───────────────────────────────────────────────────────────

@pytest.mark.parametrize("tool, args", [
    ("write_memory", {"key": "k", "value": "v"}),
    ("read_memory", {}),
    ("learn_skill", {"name": "n", "description": "d", "code": "c"}),
    ("run_skill", {"name": "n"}),
    ("list_skills", {}),
])
def test_stateful_tools_without_their_store(tool, args):
    assert "not initialised" in dispatch(tool, args)


def test_memory_round_trip():
    data: dict[str, str] = {}
    store = SimpleNamespace(
        write=data.__setitem__,
        read=data.get,
        dump=lambda: ", ".join(data) or "empty",
    )
    assert "Memory written" in dispatch("write_memory", {"key": "name", "value": "Kaushik"}, notes_store=store)
    assert dispatch("read_memory", {"key": "name"}, notes_store=store) == "Kaushik"
    assert "No memory found" in dispatch("read_memory", {"key": "nope"}, notes_store=store)
    assert dispatch("read_memory", {}, notes_store=store) == "name"


# ── send_file ────────────────────────────────────────────────────────────────

def test_send_file_only_from_data_dir(tmp_path, monkeypatch):
    from shelby import paths

    data_dir = tmp_path / "data"
    data_dir.mkdir()
    monkeypatch.setattr(paths, "DATA_DIR", data_dir)
    inside, outside = data_dir / "a.txt", tmp_path / "b.txt"
    inside.write_text("x")
    outside.write_text("y")

    outbox: list[str] = []
    assert "Queued" in dispatch("send_file", {"path": str(inside)}, outbox=outbox)
    assert outbox == [str(inside.resolve())]
    assert "outside the data directory" in dispatch("send_file", {"path": str(outside)}, outbox=outbox)
    assert "No file found" in dispatch("send_file", {"path": str(data_dir / "nope")}, outbox=outbox)
    assert "no delivery channel" in dispatch("send_file", {"path": str(inside)})


def test_send_file_blocks_escapes_and_accepts_data_relative_paths(tmp_path, monkeypatch):
    from shelby import paths

    data_dir = tmp_path / "data"
    (data_dir / "outbox").mkdir(parents=True)
    monkeypatch.setattr(paths, "DATA_DIR", data_dir)
    monkeypatch.chdir(tmp_path / "data" / "outbox")
    (data_dir / "outbox" / "a.csv").write_text("x")
    (tmp_path / "secret.txt").write_text("y")
    (data_dir / "link.txt").symlink_to(tmp_path / "secret.txt")

    outbox: list[str] = []
    assert "Queued" in dispatch("send_file", {"path": "outbox/a.csv"}, outbox=outbox)
    assert "outside the data directory" in dispatch("send_file", {"path": "../../secret.txt"}, outbox=outbox)
    assert "outside the data directory" in dispatch("send_file", {"path": str(data_dir / "link.txt")}, outbox=outbox)
    assert len(outbox) == 1
