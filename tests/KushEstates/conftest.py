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
