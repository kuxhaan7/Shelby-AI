"""The seller calling list.

Revision ID: 0006_sellers
Revises: 0005_agents
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0006_sellers"
down_revision = "0005_agents"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "sellers",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("workspace", sa.String, nullable=False),
        sa.Column("version", sa.Integer, nullable=False),
        sa.Column("data", JSONB, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("deal_id", sa.String(32), nullable=True),
    )
    op.create_index("ix_sellers_workspace_deal_id", "sellers", ["workspace", "deal_id"])


def downgrade() -> None:
    op.drop_index("ix_sellers_workspace_deal_id", table_name="sellers")
    op.drop_table("sellers")
