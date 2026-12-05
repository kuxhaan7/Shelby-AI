"""Migration 0007 renames the default agent "acquisitions" to "dodo" everywhere its name is kept."""

import json

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import text

from shelby.KushEstates import agents
from shelby.KushEstates.db import _ROOT
from tests.KushEstates.conftest import TEST_URL


def _cfg() -> Config:
    cfg = Config(str(_ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(_ROOT / "migrations"))
    cfg.attributes["url"] = TEST_URL
    return cfg


@pytest.fixture
def at_0006(db):
    """The schema as it was before the rename; put back at head afterwards."""
    command.downgrade(_cfg(), "0006_sellers")
    yield db
    command.upgrade(_cfg(), "head")


def _old_default() -> dict:
    d = agents.DEFAULT_AGENTS["dodo"].model_copy(update={"name": "acquisitions", "default_hash": None})
    return d.model_copy(update={"default_hash": agents.content_hash(d)}).model_dump(mode="json")


def _seed(conn, data: dict) -> None:
    conn.execute(
        text("INSERT INTO agents (id, workspace, version, name, data) VALUES ('a1', 'kushestates', 1, :n, CAST(:d AS jsonb))"),
        {"n": data["name"], "d": json.dumps(data)},
    )
    conn.execute(text(
        "INSERT INTO usage_ledger (ts, workspace, agent, model, input_tokens, output_tokens, "
        "cache_read_tokens, cache_write_tokens, cost_usd) "
        "VALUES (now(), 'kushestates', 'acquisitions', 'm', 1, 1, 0, 0, 0.01)"
    ))
    conn.execute(
        text("INSERT INTO approvals (id, workspace, version, status, deal_id, data) "
             "VALUES ('p1', 'kushestates', 1, 'pending', 'd1', CAST(:d AS jsonb))"),
        {"d": json.dumps({"agent": "acquisitions", "kind": "call_script"})},
    )
    conn.execute(
        text("INSERT INTO estates_settings (workspace, data) VALUES ('kushestates', CAST(:d AS jsonb))"),
        {"d": json.dumps({"agent_models": {"acquisitions": "claude-custom-1", "other": "x"}})},
    )


def test_the_rename_carries_the_row_the_history_and_the_model_choice(at_0006):
    with at_0006.begin() as conn:
        _seed(conn, _old_default())
    command.upgrade(_cfg(), "head")
    with at_0006.connect() as conn:
        rows = conn.execute(text("SELECT name, data FROM agents")).all()
        assert [r.name for r in rows] == ["dodo"] and rows[0].data["name"] == "dodo"
        # unedited default: its hash was recomputed, so a future default change still refreshes it
        assert rows[0].data["default_hash"] == agents.content_hash(agents.AgentDefinition.model_validate(rows[0].data))
        assert conn.execute(text("SELECT agent FROM usage_ledger")).scalars().all() == ["dodo"]
        assert conn.execute(text("SELECT data->>'agent' FROM approvals")).scalar() == "dodo"
        assert conn.execute(text("SELECT data->'agent_models' FROM estates_settings")).scalar() == {
            "dodo": "claude-custom-1", "other": "x"}


def test_an_edited_row_is_renamed_but_never_marked_as_an_unedited_default(at_0006):
    old = _old_default()
    old["role_prompt"] = "Edited by Kushaan."          # hash no longer matches: it was edited
    with at_0006.begin() as conn:
        _seed(conn, old)
    command.upgrade(_cfg(), "head")
    with at_0006.connect() as conn:
        data = conn.execute(text("SELECT data FROM agents")).scalar()
    assert data["name"] == "dodo" and data["role_prompt"] == "Edited by Kushaan."
    assert data["default_hash"] != agents.content_hash(agents.AgentDefinition.model_validate(data))


def test_a_dodo_row_that_already_exists_wins_over_the_old_one(at_0006):
    new = agents.DEFAULT_AGENTS["dodo"].model_dump(mode="json")
    with at_0006.begin() as conn:
        _seed(conn, _old_default())
        conn.execute(
            text("INSERT INTO agents (id, workspace, version, name, data) VALUES ('a2', 'kushestates', 1, 'dodo', CAST(:d AS jsonb))"),
            {"d": json.dumps(new)},
        )
    command.upgrade(_cfg(), "head")
    with at_0006.connect() as conn:
        assert conn.execute(text("SELECT id FROM agents")).scalars().all() == ["a2"]
