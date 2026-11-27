"""Tools are gated by role: refused when called, and not even offered to the model."""

from types import SimpleNamespace
from unittest.mock import patch

import pytest

import shelby.agent as agent_module
from shelby.agent import ShelbyAgent
from shelby.api.rbac import ANONYMOUS_USER, OWNER_USER, Role, User
from shelby.tools import TOOL_PERMISSIONS, TOOL_SCHEMAS, dispatch, schemas_for

VIEWER = User(id="v", role=Role.VIEWER, email="v@example.com")


def names(schemas):
    return {s["name"] for s in schemas}


def test_every_tool_has_a_permission():
    assert names(TOOL_SCHEMAS) == set(TOOL_PERMISSIONS)


def test_the_owner_is_offered_every_tool():
    assert names(schemas_for(OWNER_USER)) == names(TOOL_SCHEMAS)


@pytest.mark.parametrize("user", [ANONYMOUS_USER, VIEWER])
def test_other_roles_are_offered_only_harmless_tools(user):
    assert names(schemas_for(user)) == {"get_current_time", "calculate", "search_documents"}


@pytest.mark.parametrize("tool, args", [
    ("web_search", {"query": "x"}),
    ("write_memory", {"key": "a", "value": "b"}),
    ("read_memory", {}),
    ("learn_skill", {"name": "n", "description": "d", "code": "pass"}),
    ("run_skill", {"name": "n"}),
    ("list_skills", {}),
    ("send_file", {"path": "x"}),
    ("inspect_dataset", {"path": "x"}),
    ("repair_dataset", {"path": "x"}),
    ("data_quality_demo", {}),
    ("check_schema_drift", {"path": "x"}),
    ("list_schema_baselines", {}),
    ("reset_schema_baseline", {"path": "x"}),
    ("schedule_task", {"name": "n", "cron": "* * * * *", "skill_name": "s"}),
    ("list_tasks", {}),
    ("cancel_task", {"name": "n"}),
])
def test_a_viewer_is_refused_even_if_the_model_asks_for_the_tool(tool, args):
    assert dispatch(tool, args, user=VIEWER).startswith("Permission denied")


def test_a_viewer_can_still_use_the_harmless_tools():
    assert dispatch("calculate", {"expression": "3 * 7"}, user=VIEWER) == "21"


def test_the_document_search_sees_only_what_the_caller_may_see():
    seen = []

    def fake(question, visibility=None, **_):
        seen.append(visibility)
        return {"answer": "x"}

    with patch("shelby.rag.citations.answer", fake):
        dispatch("search_documents", {"question": "q q q"}, user=VIEWER)
        dispatch("search_documents", {"question": "q q q"}, user=OWNER_USER)
    assert seen == [["public"], ["public", "owner"]]


def test_an_agent_acting_for_a_viewer_sends_only_the_viewers_tools(monkeypatch):
    sent = []

    class Fake:
        def __init__(self):
            self.messages = SimpleNamespace(create=self._create)

        def _create(self, **kwargs):
            sent.append(kwargs)
            usage = SimpleNamespace(input_tokens=1, output_tokens=1,
                                    cache_read_input_tokens=0, cache_creation_input_tokens=0)
            return SimpleNamespace(stop_reason="end_turn", usage=usage,
                                   content=[SimpleNamespace(type="text", text="ok")])

    monkeypatch.setattr(agent_module.anthropic, "Anthropic", Fake)
    agent = ShelbyAgent(user=VIEWER, notes_store=SimpleNamespace(), skill_registry=SimpleNamespace())
    agent.chat([{"role": "user", "content": "hi"}])
    assert names(sent[0]["tools"]) == {"get_current_time", "calculate", "search_documents"}
