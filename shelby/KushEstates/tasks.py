"""The task store: a thin layer over VersionedRepo."""

from datetime import date

from sqlalchemy import Column, DateTime, Engine, Integer, MetaData, String, Table
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.sql import func

from shelby.KushEstates.models import Task
from shelby.KushEstates.repo import VersionedRepo

tasks_table = Table(
    "tasks",
    MetaData(),
    Column("id", String(32), primary_key=True),
    Column("workspace", String, nullable=False),
    Column("version", Integer, nullable=False),
    Column("data", JSONB, nullable=False),
    Column("created_at", DateTime(timezone=True), server_default=func.now(), nullable=False),
    Column("updated_at", DateTime(timezone=True), server_default=func.now(), nullable=False),
    Column("status", String, nullable=False),
    Column("assignee", String, nullable=False),
    Column("deal_id", String(32), nullable=True),
)


class TaskStore:
    def __init__(self, engine: Engine):
        self.repo = VersionedRepo(
            engine,
            tasks_table,
            Task,
            index=lambda t: {"status": t.status, "assignee": t.assignee, "deal_id": t.deal_id},
        )

    def create(
        self,
        title: str,
        *,
        assignee: str,
        source: str,
        deal_id: str | None = None,
        due: date | None = None,
    ) -> Task:
        return self.repo.create(
            Task(title=title, assignee=assignee, source=source, deal_id=deal_id, due=due)
        )

    def get(self, task_id: str) -> Task:
        return self.repo.get(task_id)

    def list(self, status: str | None = None, deal_id: str | None = None) -> list[Task]:
        filters = {k: v for k, v in {"status": status, "deal_id": deal_id}.items() if v is not None}
        return self.repo.list(**filters)

    def update(self, task: Task, expected_version: int) -> Task:
        return self.repo.update(task, expected_version)
