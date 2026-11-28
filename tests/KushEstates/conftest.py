import os

import pytest
from sqlalchemy import inspect, text

from shelby.KushEstates.db import get_engine, run_migrations

TEST_URL = os.environ.get(
    "SHELBY_TEST_DATABASE_URL", "postgresql+psycopg://shelby:shelby@localhost:5432/shelby_test"
)


@pytest.fixture(scope="session")
def engine():
    eng = get_engine(TEST_URL)
    try:
        with eng.connect():
            pass
    except Exception as exc:
        pytest.fail("Start Postgres: docker compose up -d postgres (%s)" % exc, pytrace=False)
    run_migrations(TEST_URL)
    return eng


@pytest.fixture
def db(engine):
    names = [t for t in inspect(engine).get_table_names() if t != "alembic_version"]
    if names:
        with engine.begin() as conn:
            conn.execute(text("TRUNCATE " + ", ".join('"%s"' % n for n in names) + " CASCADE"))
    yield engine


@pytest.fixture
def fake_model(monkeypatch):
    """Scripted fake Anthropic client; see tests/KushEstates/fakes.py for how to script replies."""
    from tests.KushEstates.fakes import FakeClient

    monkeypatch.setattr("shelby.agent.anthropic.Anthropic", FakeClient)
    FakeClient.script, FakeClient.chunks, FakeClient.last = [], [], None
    return FakeClient
