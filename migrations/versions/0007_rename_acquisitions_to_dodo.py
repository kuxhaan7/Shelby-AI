"""Rename the default agent "acquisitions" to "dodo", keeping its history.

Revision ID: 0007_dodo
Revises: 0006_sellers

Four places carry the agent's name: its row in `agents`, the usage ledger, each approval's
`data.agent`, and the owner's per-agent model choice in `estates_settings.data.agent_models`.
Without this, the old row would keep winning the stage lookup (it sorts before "dodo") and the
spend history would be split across two names.

An unedited default row carries `default_hash`, the SHA-256 of its content. The name is part of
that content, so the hash is recomputed here for a row that was unedited; an edited row keeps
its (now non-matching) hash and so is, as before, never refreshed from code.
"""

import hashlib
import json

import sqlalchemy as sa
from alembic import op

revision = "0007_dodo"
down_revision = "0006_sellers"
branch_labels = None
depends_on = None

OLD, NEW = "acquisitions", "dodo"


def _hash(data: dict) -> str:
    content = {k: v for k, v in data.items() if k != "default_hash"}
    return hashlib.sha256(json.dumps(content, sort_keys=True).encode("utf-8")).hexdigest()


def _rename_agent_rows(src: str, dst: str) -> None:
    conn = op.get_bind()
    rows = conn.execute(sa.text("SELECT id, workspace, data FROM agents WHERE name = :n"), {"n": src}).all()
    for row in rows:
        taken = conn.execute(
            sa.text("SELECT 1 FROM agents WHERE workspace = :w AND name = :n"), {"w": row.workspace, "n": dst}
        ).first()
        if taken:
            # The new name already has a row (the app seeded it before this ran): keep that one.
            conn.execute(sa.text("DELETE FROM agents WHERE id = :i"), {"i": row.id})
            continue
        data = dict(row.data)
        unedited = bool(data.get("default_hash")) and _hash(data) == data["default_hash"]
        data["name"] = dst
        if unedited:
            data["default_hash"] = _hash(data)
        conn.execute(
            sa.text("UPDATE agents SET name = :n, data = CAST(:d AS jsonb), version = version + 1 WHERE id = :i"),
            {"n": dst, "d": json.dumps(data), "i": row.id},
        )


def _rename_everywhere(src: str, dst: str) -> None:
    conn = op.get_bind()
    _rename_agent_rows(src, dst)
    conn.execute(sa.text("UPDATE usage_ledger SET agent = :d WHERE agent = :s"), {"s": src, "d": dst})
    conn.execute(
        sa.text("UPDATE approvals SET data = jsonb_set(data, '{agent}', to_jsonb(CAST(:d AS text))) "
                "WHERE data->>'agent' = :s"),
        {"s": src, "d": dst},
    )
    for row in conn.execute(sa.text("SELECT workspace, data FROM estates_settings")).all():
        models = dict(row.data.get("agent_models") or {})
        if src not in models:
            continue
        chosen = models.pop(src)
        models.setdefault(dst, chosen)
        conn.execute(
            sa.text("UPDATE estates_settings SET data = CAST(:d AS jsonb) WHERE workspace = :w"),
            {"d": json.dumps({**row.data, "agent_models": models}), "w": row.workspace},
        )


def upgrade() -> None:
    _rename_everywhere(OLD, NEW)


def downgrade() -> None:
    _rename_everywhere(NEW, OLD)
