"""Agent definitions, one row per name per workspace.

Revision ID: 0005_agents
Revises: 0004_settings_ledger
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0005_agents"
down_revision = "0004_settings_ledger"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "agents",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("workspace", sa.String, nullable=False),
        sa.Column("version", sa.Integer, nullable=False),
        sa.Column("data", JSONB, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("name", sa.String, nullable=False),
        sa.UniqueConstraint("workspace", "name", name="uq_agents_workspace_name"),
    )


def downgrade() -> None:
    op.drop_table("agents")
