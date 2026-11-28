"""Estates settings (one row per workspace) and the insert-only usage ledger.

Revision ID: 0004_settings_ledger
Revises: 0003
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0004_settings_ledger"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "estates_settings",
        sa.Column("workspace", sa.String, primary_key=True),
        sa.Column("data", JSONB, nullable=False),
    )
    op.create_table(
        "usage_ledger",
        sa.Column("id", sa.BigInteger, primary_key=True, autoincrement=True),
        sa.Column("ts", sa.DateTime(timezone=True), nullable=False),
        sa.Column("workspace", sa.String, nullable=False),
        sa.Column("agent", sa.String, nullable=False),
        sa.Column("deal_id", sa.String(32), nullable=True),
        sa.Column("model", sa.String, nullable=False),
        sa.Column("input_tokens", sa.Integer, nullable=False),
        sa.Column("output_tokens", sa.Integer, nullable=False),
        sa.Column("cache_read_tokens", sa.Integer, nullable=False),
        sa.Column("cache_write_tokens", sa.Integer, nullable=False),
        sa.Column("cost_usd", sa.Numeric(14, 6), nullable=False),
    )
    op.create_index("ix_usage_ledger_workspace_ts", "usage_ledger", ["workspace", "ts"])


def downgrade() -> None:
    op.drop_index("ix_usage_ledger_workspace_ts", table_name="usage_ledger")
    op.drop_table("usage_ledger")
    op.drop_table("estates_settings")
