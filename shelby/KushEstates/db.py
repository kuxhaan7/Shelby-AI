"""PostgreSQL access for KushEstates. The database is optional: nothing here connects at import."""

import os
from functools import lru_cache
from pathlib import Path

from sqlalchemy import Engine, create_engine, text

_ROOT = Path(__file__).resolve().parents[2]
_MIGRATION_LOCK = 7_261_001  # arbitrary constant shared by every instance


def database_url() -> str | None:
    url = os.environ.get("SHELBY_DATABASE_URL")
    if not url:
        return None
    for old in ("postgresql://", "postgres://"):
        if url.startswith(old):
            return "postgresql+psycopg://" + url[len(old):]
    return url


@lru_cache(maxsize=None)
def _engine(url: str) -> Engine:
    # Small pool: db-f1-micro allows about 25 connections across every Cloud Run instance.
    return create_engine(url, pool_pre_ping=True, pool_size=3, max_overflow=2)


def get_engine(url: str | None = None) -> Engine:
    url = url or database_url()
    if not url:
        raise RuntimeError("SHELBY_DATABASE_URL is not set")
    return _engine(url)


def run_migrations(url: str | None = None) -> None:
    """Alembic `upgrade head`, serialised across instances by a Postgres advisory lock."""
    from alembic import command
    from alembic.config import Config

    url = url or database_url()
    if not url:
        raise RuntimeError("SHELBY_DATABASE_URL is not set")
    cfg = Config(str(_ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(_ROOT / "migrations"))
    cfg.attributes["url"] = url
    with get_engine(url).connect() as lock_conn:
        lock_conn.execute(text("SELECT pg_advisory_lock(:k)"), {"k": _MIGRATION_LOCK})
        try:
            command.upgrade(cfg, "head")
        finally:
            lock_conn.execute(text("SELECT pg_advisory_unlock(:k)"), {"k": _MIGRATION_LOCK})
            lock_conn.commit()
