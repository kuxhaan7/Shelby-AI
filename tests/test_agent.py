"""Agent loop tests with a scripted fake model — no API key, no network."""

from types import SimpleNamespace

import anthropic
import httpx
import pytest

import shelby.agent as agent_module
from shelby.agent import MODEL_CHAIN, ShelbyAgent


def _usage():
    return SimpleNamespace(
        input_tokens=1, output_tokens=1, cache_read_input_tokens=0, cache_creation_input_tokens=0
    )


def _reply(stop_reason, *blocks):
    return SimpleNamespace(stop_reason=stop_reason, content=list(blocks), usage=_usage())


def _text(text):
    return SimpleNamespace(type="text", text=text)


def _tool_use(name, args, id="t1"):
    return SimpleNamespace(type="tool_use", name=name, input=args, id=id)


class FakeClient:
    """Stands in for anthropic.Anthropic: plays back scripted responses (or raises
    scripted exceptions) from messages.create, recording each call."""

    script: list = []

    def __init__(self):
        self.calls: list[dict] = []
        self.messages = SimpleNamespace(create=self._create)

    def _create(self, **kwargs):
        self.calls.append(kwargs)
        item = self.script.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


@pytest.fixture
def agent(monkeypatch):
    monkeypatch.setattr(agent_module.anthropic, "Anthropic", FakeClient)
    FakeClient.script = []
    return ShelbyAgent(notes_store=SimpleNamespace(), skill_registry=SimpleNamespace())


def test_plain_reply(agent):
    FakeClient.script = [_reply("end_turn", _text("hello"))]
    assert agent.chat([{"role": "user", "content": "hi"}]) == "hello"


def test_tool_call_result_is_fed_back_to_the_model(agent):
    FakeClient.script = [
        _reply("tool_use", _tool_use("calculate", {"expression": "2 + 2"})),
        _reply("end_turn", _text("The answer is 4")),
    ]
    text, usage = agent.chat_with_usage([{"role": "user", "content": "2+2?"}])

    assert text == "The answer is 4"
    assert usage.input_tokens == 2  # both model calls were counted
    second_call_messages = agent._client.calls[1]["messages"]
    tool_result = second_call_messages[-1]["content"][0]
    assert tool_result["type"] == "tool_result"
    assert tool_result["tool_use_id"] == "t1"
    assert tool_result["content"] == "4"


def test_unknown_tool_is_reported_not_raised(agent):
    FakeClient.script = [
        _reply("tool_use", _tool_use("does_not_exist", {})),
        _reply("end_turn", _text("ok")),
    ]
    assert agent.chat([{"role": "user", "content": "x"}]) == "ok"
    result = agent._client.calls[1]["messages"][-1]["content"][0]["content"]
    assert "Unknown tool" in result


def test_stops_after_max_iterations(agent):
    FakeClient.script = [_reply("tool_use", _tool_use("get_current_time", {}, id=f"t{i}")) for i in range(5)]
    assert agent.chat([{"role": "user", "content": "x"}], max_iterations=3) == "Max iterations reached."
    assert len(agent._client.calls) == 3


def test_falls_back_to_next_model_on_transient_error(agent):
    transient = anthropic.APIConnectionError(request=httpx.Request("POST", "https://example.invalid"))
    FakeClient.script = [transient, _reply("end_turn", _text("recovered"))]

    text, usage = agent.chat_with_usage([{"role": "user", "content": "hi"}])

    assert text == "recovered"
    assert [c["model"] for c in agent._client.calls] == MODEL_CHAIN[:2]
    assert usage.model == MODEL_CHAIN[1]


def test_non_transient_error_is_not_retried(agent):
    FakeClient.script = [ValueError("bad request")]
    with pytest.raises(ValueError):
        agent.chat([{"role": "user", "content": "hi"}])
    assert len(agent._client.calls) == 1


def test_system_prompt_and_tools_are_sent_with_cache_markers(agent):
    FakeClient.script = [_reply("end_turn", _text("hi"))]
    agent.chat([{"role": "user", "content": "hi"}])
    call = agent._client.calls[0]
    assert call["system"][0]["cache_control"] == {"type": "ephemeral"}
    assert call["tools"][-1]["cache_control"] == {"type": "ephemeral"}
    assert {t["name"] for t in call["tools"]} >= {"web_search", "calculate", "read_memory"}


def test_public_agent_has_no_tools_no_stores_and_the_public_prompt(monkeypatch):
    monkeypatch.setattr(agent_module.anthropic, "Anthropic", FakeClient)
    FakeClient.script = [_reply("end_turn", _text("hi"))]
    public = ShelbyAgent(public=True)

    assert public._notes is None and public._skills is None
    assert public.chat([{"role": "user", "content": "hello"}]) == "hi"
    call = public._client.calls[0]
    assert "tools" not in call
    assert "no tools" in call["system"][0]["text"]
