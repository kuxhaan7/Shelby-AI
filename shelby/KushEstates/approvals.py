"""The approval store: a thin layer over VersionedRepo."""

from sqlalchemy import Column, DateTime, Engine, Integer, MetaData, String, Table
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.sql import func

from shelby.KushEstates.models import Approval
from shelby.KushEstates.repo import VersionedRepo

approvals_table = Table(
    "approvals",
    MetaData(),
    Column("id", String(32), primary_key=True),
    Column("workspace", String, nullable=False),
    Column("version", Integer, nullable=False),
    Column("data", JSONB, nullable=False),
    Column("created_at", DateTime(timezone=True), server_default=func.now(), nullable=False),
    Column("updated_at", DateTime(timezone=True), server_default=func.now(), nullable=False),
    Column("status", String, nullable=False),
    Column("deal_id", String(32), nullable=False),
)


class ApprovalStore:
    def __init__(self, engine: Engine):
        self.repo = VersionedRepo(
            engine,
            approvals_table,
            Approval,
            index=lambda a: {"status": a.status, "deal_id": a.deal_id},
        )

    def create(self, **fields) -> Approval:
        return self.repo.create(Approval(**fields))

    def get(self, approval_id: str) -> Approval:
        return self.repo.get(approval_id)

    def list(self, status: str | None = None, deal_id: str | None = None) -> list[Approval]:
        filters = {k: v for k, v in {"status": status, "deal_id": deal_id}.items() if v is not None}
        return self.repo.list(**filters)

    def update(self, approval: Approval, expected_version: int) -> Approval:
        return self.repo.update(approval, expected_version)
