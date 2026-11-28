"""Role-scoped agents (own prompt, tools, model, usage sink) and the owner-chat ledger hookup."""

from datetime import datetime, timezone

import pytest

from shelby.agent import MODEL_CHAIN, ShelbyAgent
from shelby.KushEstates.ledger import Ledger
from shelby.prompts import SYSTEM_PROMPT
from shelby.tools import schemas_for
from shelby.api.rbac import OWNER_USER
from tests.KushEstates.fakes import reply, text, tool_use

MSG = [{"role": "user", "content": "hi"}]


def _tool_names(call):
    return [t["name"] for t in call.get("tools", [])]


def test_allowed_tools_limits_the_tools_sent_to_the_model(fake_model):
    fake_model.script += [reply("end_turn", text("ok"))]
    ShelbyAgent(allowed_tools=frozenset({"calculate"})).chat(MSG)
    call = fake_model.last.calls[0]
    assert _tool_names(call) == ["calculate"]
    assert call["tools"][-1]["cache_control"] == {"type": "ephemeral"}


def test_a_tool_outside_allowed_tools_is_refused_even_if_the_model_asks(fake_model):
    fake_model.script += [
        reply("tool_use", tool_use("web_search", {"query": "x"})),
        reply("end_turn", text("done")),
    ]
    ShelbyAgent(allowed_tools=frozenset({"calculate"})).chat(MSG)
    result = fake_model.last.calls[1]["messages"][-1]["content"][0]["content"]
    assert "not available to this agent" in result


def test_system_override_replaces_the_default_prompt(fake_model):
    fake_model.script += [reply("end_turn", text("ok"))]
    ShelbyAgent(system="You are the Scout.").chat(MSG)
    system = fake_model.last.calls[0]["system"]
    assert system[0]["text"] == "You are the Scout."
    assert system[0]["cache_control"] == {"type": "ephemeral"}


def test_model_override_is_tried_first_then_the_chain(fake_model, monkeypatch):
    import anthropic
    from types import SimpleNamespace

    boom = anthropic.APIStatusError(
        "overloaded", response=SimpleNamespace(status_code=529, headers={}, request=None), body=None
    )
    fake_model.script += [boom, reply("end_turn", text("ok"))]
    a = ShelbyAgent(model="claude-custom-1")
    a.chat(MSG)
    models = [c["model"] for c in fake_model.last.calls]
    assert models == ["claude-custom-1", MODEL_CHAIN[0]]


def test_usage_sink_receives_the_final_token_usage_once(fake_model):
    fake_model.script += [
        reply("tool_use", tool_use("calculate", {"expression": "1+1"})),
        reply("end_turn", text("ok")),
    ]
    seen = []
    ShelbyAgent(usage_sink=seen.append).chat(MSG)
    assert len(seen) == 1
    assert seen[0].input_tokens == 2 and seen[0].output_tokens == 2
    assert seen[0].cost_usd > 0


def test_a_failing_usage_sink_does_not_break_the_chat(fake_model):
    fake_model.script += [reply("end_turn", text("fine"))]

    def bad(_usage):
        raise RuntimeError("sink down")

    assert ShelbyAgent(usage_sink=bad).chat(MSG) == "fine"


def test_default_agent_behavior_is_unchanged(fake_model):
    fake_model.script += [reply("end_turn", text("ok"))]
    assert ShelbyAgent().chat(MSG) == "ok"
    call = fake_model.last.calls[0]
    assert call["model"] == MODEL_CHAIN[0]
    assert call["system"][0]["text"] == SYSTEM_PROMPT
    assert _tool_names(call) == [s["name"] for s in schemas_for(OWNER_USER)]


# --- owner chat and the ledger ---

@pytest.fixture
def owner_client(fake_model, tmp_path, monkeypatch):
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient

    import shelby.paths as paths
    from shelby.api import main

    monkeypatch.setattr(paths, "DATA_DIR", tmp_path)
    monkeypatch.setenv("SHELBY_OWNER_TOKEN", "owner-secret")
    monkeypatch.delenv("ELEVENLABS_API_KEY", raising=False)
    monkeypatch.setattr(main, "_owner_agent", None)
    with TestClient(main.app) as c:
        yield c


def _owner_chat(client):
    return client.post(
        "/chat", json={"messages": [{"role": "user", "content": "hi"}]},
        headers={"Authorization": "Bearer owner-secret"},
    )


@pytest.fixture
def owner_client_with_db(db, monkeypatch, request):
    """The owner client for an app started with a database (the container is built at startup)."""
    from tests.KushEstates.conftest import TEST_URL

    monkeypatch.setenv("SHELBY_DATABASE_URL", TEST_URL)
    return request.getfixturevalue("owner_client")


def test_owner_chat_writes_a_ledger_entry_tagged_shelby(owner_client_with_db, fake_model, db):
    owner_client = owner_client_with_db
    fake_model.script += [reply("end_turn", text("hello"))]
    assert _owner_chat(owner_client).status_code == 200
    rows = Ledger(db).entries(datetime.now(timezone.utc).date())
    assert len(rows) == 1
    assert (rows[0].agent, rows[0].deal_id, rows[0].workspace) == ("shelby", None, "kushestates")
    assert rows[0].input_tokens == 1


def test_owner_chat_still_works_with_no_database_configured(owner_client, fake_model, monkeypatch):
    monkeypatch.delenv("SHELBY_DATABASE_URL", raising=False)
    fake_model.script += [reply("end_turn", text("hello"))]
    r = _owner_chat(owner_client)
    assert r.status_code == 200
