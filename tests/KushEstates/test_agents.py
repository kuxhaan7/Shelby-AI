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
