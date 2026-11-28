"""A generic repository: JSONB documents with real columns for what we filter on,
and compare-and-swap updates on a `version` column."""

import logging
import re
import uuid
from typing import Any, Callable, Generic, TypeVar

from pydantic import BaseModel, ValidationError
from sqlalchemy import Engine, Table, insert, select, update as sa_update
from sqlalchemy.sql import func

log = logging.getLogger(__name__)
M = TypeVar("M", bound=BaseModel)
_ID = re.compile(r"[0-9a-f]{32}")


class NotFound(KeyError):
    pass


class VersionConflict(Exception):
    def __init__(self, current_version: int):
        super().__init__(f"version conflict: current version is {current_version}")
        self.current_version = current_version


class VersionedRepo(Generic[M]):
    def __init__(
        self,
        engine: Engine,
        table: Table,
        model: type[M],
        workspace: str = "kushestates",
        index: Callable[[M], dict[str, Any]] = lambda m: {},
    ):
        self.engine, self.table, self.model = engine, table, model
        self.workspace, self.index = workspace, index

    def create(self, record: M) -> M:
        rid = record.id if _ID.fullmatch(record.id or "") else uuid.uuid4().hex
        saved = record.model_copy(update={"id": rid, "version": 1})
        values = {
            "id": rid,
            "workspace": self.workspace,
            "version": 1,
            "data": saved.model_dump(mode="json"),
            **self.index(saved),
        }
        with self.engine.begin() as conn:
            conn.execute(insert(self.table).values(**values))
        return saved

    def get(self, record_id: str) -> M:
        if not _ID.fullmatch(record_id or ""):
            raise NotFound(record_id)
        t = self.table
        with self.engine.connect() as conn:
            row = conn.execute(
                select(t.c.data).where(t.c.id == record_id, t.c.workspace == self.workspace)
            ).first()
        if row is None:
            raise NotFound(record_id)
        return self.model.model_validate(row[0])

    def list(self, **filters: Any) -> list[M]:
        t = self.table
        query = select(t.c.id, t.c.data).where(t.c.workspace == self.workspace)
        for name, value in filters.items():
            query = query.where(t.c[name] == value)
        query = query.order_by(t.c.created_at.desc(), t.c.id)
        with self.engine.connect() as conn:
            rows = conn.execute(query).all()
        out: list[M] = []
        for rid, data in rows:
            try:
                out.append(self.model.model_validate(data))
            except ValidationError:
                log.warning("skipping %s row %s: stored data no longer validates", t.name, rid)
        return out

    def update(self, record: M, expected_version: int) -> M:
        t = self.table
        saved = record.model_copy(update={"version": expected_version + 1})
        values = {
            "version": expected_version + 1,
            "data": saved.model_dump(mode="json"),
            "updated_at": func.now(),
            **self.index(saved),
        }
        with self.engine.begin() as conn:
            result = conn.execute(
                sa_update(t)
                .where(
                    t.c.id == record.id,
                    t.c.workspace == self.workspace,
                    t.c.version == expected_version,
                )
                .values(**values)
            )
            if result.rowcount == 1:
                return saved
            current = conn.execute(
                select(t.c.version).where(t.c.id == record.id, t.c.workspace == self.workspace)
            ).first()
        if current is None:
            raise NotFound(record.id)
        raise VersionConflict(current[0])
