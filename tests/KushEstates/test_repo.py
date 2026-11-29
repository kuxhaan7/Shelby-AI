import logging
import threading
import time

import pytest
from pydantic import BaseModel
from sqlalchemy import Column, DateTime, Integer, MetaData, String, Table, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.sql import func

from shelby.KushEstates import db as kdb
from shelby.KushEstates.repo import NotFound, VersionConflict, VersionedRepo


class Thing(BaseModel):
    id: str = ""
    version: int = 0
    name: str
    color: str = "red"


@pytest.fixture
def things(db):
    table = Table(
        "things",
        MetaData(),
        Column("id", String(32), primary_key=True),
        Column("workspace", String, nullable=False),
        Column("version", Integer, nullable=False),
        Column("data", JSONB, nullable=False),
        Column("created_at", DateTime(timezone=True), server_default=func.now(), nullable=False),
        Column("updated_at", DateTime(timezone=True), server_default=func.now(), nullable=False),
        Column("color", String),
    )
    table.drop(db, checkfirst=True)
    table.create(db)
    yield table
    table.drop(db, checkfirst=True)


@pytest.fixture
def repo(db, things):
    return VersionedRepo(db, things, Thing, index=lambda m: {"color": m.color})


def test_create_then_get_round_trips_and_sets_version_1(repo):
    made = repo.create(Thing(name="a"))
    assert made.version == 1 and len(made.id) == 32
    assert repo.get(made.id) == made


def test_update_with_current_version_bumps_version(repo):
    made = repo.create(Thing(name="a"))
    updated = repo.update(made.model_copy(update={"name": "b"}), expected_version=1)
    assert updated.version == 2
    assert repo.get(made.id).name == "b"


def test_update_with_stale_version_raises_version_conflict_carrying_the_current_one(repo):
    made = repo.create(Thing(name="a"))
    repo.update(made.model_copy(update={"name": "b"}), expected_version=1)
    with pytest.raises(VersionConflict) as exc:
        repo.update(made.model_copy(update={"name": "c"}), expected_version=1)
    assert exc.value.current_version == 2


def test_two_concurrent_updates_with_the_same_version_only_one_wins(repo):
    made = repo.create(Thing(name="a"))
    barrier = threading.Barrier(2)
    results = []

    def attempt(name):
        barrier.wait()
        try:
            repo.update(made.model_copy(update={"name": name}), expected_version=1)
            results.append("ok")
        except VersionConflict:
            results.append("conflict")

    threads = [threading.Thread(target=attempt, args=(n,)) for n in ("x", "y")]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sorted(results) == ["conflict", "ok"]
    assert repo.get(made.id).version == 2


@pytest.mark.parametrize("bad", ["../../x", "a/b", ""])
def test_get_rejects_ids_that_are_not_32_hex_chars(bad):
    class Boom:
        def connect(self):
            raise AssertionError("touched the database")

        begin = connect

    repo = VersionedRepo(Boom(), Table("t", MetaData(), Column("id", String)), Thing)
    with pytest.raises(NotFound):
        repo.get(bad)


def test_list_skips_a_row_that_no_longer_validates_and_warns(repo, db, caplog):
    good = repo.create(Thing(name="a"))
    with db.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO things (id, workspace, version, data, color) "
                "VALUES (:id, 'kushestates', 1, '{\"id\": 1}', 'red')"
            ),
            {"id": "f" * 32},
        )
    with caplog.at_level(logging.WARNING):
        found = repo.list()
    assert found == [good]
    assert any("no longer validates" in r.message for r in caplog.records)


def test_list_filters_on_indexed_columns_newest_first(repo):
    first = repo.create(Thing(name="1", color="red"))
    repo.create(Thing(name="2", color="blue"))
    third = repo.create(Thing(name="3", color="red"))
    assert [t.id for t in repo.list(color="red")] == [third.id, first.id]
    assert len(repo.list()) == 3


def test_queries_are_scoped_to_the_workspace(repo, db, things):
    made = repo.create(Thing(name="a"))
    other = VersionedRepo(db, things, Thing, workspace="other")
    assert other.list() == []
    with pytest.raises(NotFound):
        other.get(made.id)
    with pytest.raises(NotFound):
        other.update(made, expected_version=1)


def test_run_migrations_is_idempotent_and_safe_from_two_threads(engine):
    url = str(engine.url.render_as_string(hide_password=False))
    kdb.run_migrations(url)
    kdb.run_migrations(url)
    errors = []

    def go():
        try:
            kdb.run_migrations(url)
        except Exception as exc:  # pragma: no cover
            errors.append(exc)

    threads = [threading.Thread(target=go) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert errors == []

    # The advisory lock really serialises: while another session holds it, migrations wait.
    with engine.connect() as holder:
        holder.execute(text("SELECT pg_advisory_lock(:k)"), {"k": kdb._MIGRATION_LOCK})
        waiter = threading.Thread(target=go)
        waiter.start()
        time.sleep(1)
        assert waiter.is_alive()
        holder.execute(text("SELECT pg_advisory_unlock(:k)"), {"k": kdb._MIGRATION_LOCK})
        holder.commit()
        waiter.join(timeout=30)
        assert not waiter.is_alive()
    assert errors == []


def test_database_url_rewrites_plain_postgres_scheme_and_is_none_when_unset(monkeypatch):
    monkeypatch.delenv("SHELBY_DATABASE_URL", raising=False)
    assert kdb.database_url() is None
    monkeypatch.setenv("SHELBY_DATABASE_URL", "postgresql://u:p@h:5432/d")
    assert kdb.database_url() == "postgresql+psycopg://u:p@h:5432/d"
    monkeypatch.setenv("SHELBY_DATABASE_URL", "postgresql+psycopg://u:p@h/d")
    assert kdb.database_url() == "postgresql+psycopg://u:p@h/d"


def test_the_engine_pool_is_small_enough_for_a_micro_database(engine):
    # db-f1-micro allows about 25 connections, shared by every Cloud Run instance.
    assert engine.pool.size() == 3
    assert engine.pool._max_overflow == 2
