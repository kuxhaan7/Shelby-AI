"""Agent definitions: safe tools only, Postgres-backed registry, defaults that never overwrite."""

import logging
import uuid

import pytest
from sqlalchemy import insert

from shelby.KushEstates.agents import (
    DEFAULT_AGENTS, SAFE_TOOLS, AgentDefinition, AgentRegistry, agents_table,
)
from shelby.KushEstates.models import Stage


@pytest.fixture
def registry(db):
    reg = AgentRegistry(db)
    reg.ensure_defaults()
    return reg


def test_default_acquisitions_agent_only_has_safe_tools_and_covers_lead_analysis_offer(registry):
    acq = registry.get("acquisitions")
    assert acq == DEFAULT_AGENTS["acquisitions"]
    assert set(acq.allowed_tools) == SAFE_TOOLS
    assert acq.stages == [Stage.LEAD, Stage.ANALYSIS, Stage.OFFER]
    prompt = acq.role_prompt
    for phrase in ("Kushaan", "I never contact anyone", "Computed analysis", "equitable interest", "search_documents",
                   "web_search", "call_script", "call_summary", "deal_analysis", "offer"):
        assert phrase in prompt
    assert [a.name for a in registry.list()] == ["acquisitions"]


def test_putting_an_agent_that_lists_send_file_is_rejected(registry):
    with pytest.raises(ValueError):
        AgentDefinition(name="rogue", role_prompt="x", allowed_tools=["send_file"], stages=[Stage.LEAD])
    sneaky = AgentDefinition.model_construct(
        name="rogue", role_prompt="x", model=None, allowed_tools=["calculate", "send_file"],
        stages=[Stage.LEAD],
    )
    with pytest.raises(ValueError):
        registry.put(sneaky)
    assert [a.name for a in registry.list()] == ["acquisitions"]


def test_a_stored_agent_row_with_a_forbidden_tool_is_skipped_on_list_with_a_warning(registry, db, caplog):
    with db.begin() as conn:
        conn.execute(insert(agents_table).values(
            id=uuid.uuid4().hex, workspace="kushestates", version=1, name="rogue",
            data={"name": "rogue", "role_prompt": "x", "model": None,
                  "allowed_tools": ["send_file"], "stages": ["lead"]},
        ))
    with caplog.at_level(logging.WARNING):
        names = [a.name for a in registry.list()]
    assert names == ["acquisitions"]
    assert "rogue" in caplog.text


def test_ensure_defaults_does_not_overwrite_an_edited_agent(registry):
    edited = DEFAULT_AGENTS["acquisitions"].model_copy(update={"role_prompt": "Edited by Kushaan."})
    registry.put(edited)
    registry.ensure_defaults()
    assert registry.get("acquisitions").role_prompt == "Edited by Kushaan."
    assert len(registry.list()) == 1


def test_get_of_a_missing_agent_raises_not_found(registry):
    from shelby.KushEstates.repo import NotFound

    with pytest.raises(NotFound):
        registry.get("nobody")


# --- refreshing unedited defaults from code (Ruling 25) ---

def _new_default(monkeypatch, **changes):
    from shelby.KushEstates import agents

    old = DEFAULT_AGENTS["acquisitions"]
    new = agents.with_default_hash(old.model_copy(update=changes))
    monkeypatch.setitem(agents.DEFAULT_AGENTS, "acquisitions", new)
    return new


def test_a_default_is_stored_with_the_hash_of_its_content(registry):
    acq = registry.get("acquisitions")
    from shelby.KushEstates.agents import content_hash

    assert acq.default_hash and acq.default_hash == content_hash(acq)
    assert len(acq.default_hash) == 64


def test_content_hash_ignores_the_stored_hash_and_tracks_every_content_field():
    from shelby.KushEstates.agents import content_hash

    acq = DEFAULT_AGENTS["acquisitions"]
    assert content_hash(acq) == content_hash(acq.model_copy(update={"default_hash": None}))
    for change in ({"role_prompt": "x"}, {"model": "m"}, {"allowed_tools": ["calculate"]},
                   {"stages": [Stage.LEAD]}):
        assert content_hash(acq.model_copy(update=change)) != content_hash(acq)


def test_ensure_defaults_refreshes_an_unedited_default_when_the_code_changes(registry, monkeypatch):
    new = _new_default(monkeypatch, role_prompt="New prompt from code.", stages=[Stage.LEAD])
    registry.ensure_defaults()
    acq = registry.get("acquisitions")
    assert acq == new
    assert acq.role_prompt == "New prompt from code." and acq.stages == [Stage.LEAD]


def test_ensure_defaults_leaves_an_edited_default_alone_when_the_code_changes(registry, monkeypatch):
    edited = registry.get("acquisitions").model_copy(update={"role_prompt": "Edited by Kushaan."})
    registry.put(edited)  # keeps the old default_hash, which no longer matches the body
    _new_default(monkeypatch, role_prompt="New prompt from code.")
    registry.ensure_defaults()
    assert registry.get("acquisitions").role_prompt == "Edited by Kushaan."


def test_ensure_defaults_leaves_a_row_with_no_stored_hash_alone(registry, monkeypatch):
    old_prompt = DEFAULT_AGENTS["acquisitions"].role_prompt
    registry.put(registry.get("acquisitions").model_copy(update={"default_hash": None}))
    _new_default(monkeypatch, role_prompt="New prompt from code.")
    registry.ensure_defaults()
    assert registry.get("acquisitions").role_prompt == old_prompt
