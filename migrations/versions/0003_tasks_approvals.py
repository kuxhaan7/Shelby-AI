"""Tasks and approvals tables with indexed status, assignee and deal_id.

Revision ID: 0003
Revises: 0002
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def _shared() -> list[sa.Column]:
    return [
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("workspace", sa.String, nullable=False),
        sa.Column("version", sa.Integer, nullable=False),
        sa.Column("data", JSONB, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    ]


def upgrade() -> None:
    op.create_table(
        "tasks",
        *_shared(),
        sa.Column("status", sa.String, nullable=False),
        sa.Column("assignee", sa.String, nullable=False),
        sa.Column("deal_id", sa.String(32), nullable=True),
    )
    op.create_index("ix_tasks_workspace_status", "tasks", ["workspace", "status"])
    op.create_index("ix_tasks_workspace_assignee", "tasks", ["workspace", "assignee"])
    op.create_index("ix_tasks_workspace_deal_id", "tasks", ["workspace", "deal_id"])
    op.create_table(
        "approvals",
        *_shared(),
        sa.Column("status", sa.String, nullable=False),
        sa.Column("deal_id", sa.String(32), nullable=False),
    )
    op.create_index("ix_approvals_workspace_status", "approvals", ["workspace", "status"])
    op.create_index("ix_approvals_workspace_deal_id", "approvals", ["workspace", "deal_id"])


def downgrade() -> None:
    op.drop_index("ix_approvals_workspace_deal_id", table_name="approvals")
    op.drop_index("ix_approvals_workspace_status", table_name="approvals")
    op.drop_table("approvals")
    op.drop_index("ix_tasks_workspace_deal_id", table_name="tasks")
    op.drop_index("ix_tasks_workspace_assignee", table_name="tasks")
    op.drop_index("ix_tasks_workspace_status", table_name="tasks")
    op.drop_table("tasks")
