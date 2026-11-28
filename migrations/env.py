"""Alembic environment: the URL comes from shelby.KushEstates.db, not from alembic.ini."""

from alembic import context
from sqlalchemy import create_engine, pool

from shelby.KushEstates.db import database_url

config = context.config


def run_migrations_online() -> None:
    url = config.attributes.get("url") or database_url()
    if not url:
        raise RuntimeError("SHELBY_DATABASE_URL is not set")
    engine = create_engine(url, poolclass=pool.NullPool)
    with engine.connect() as connection:
        context.configure(connection=connection, target_metadata=None)
        with context.begin_transaction():
            context.run_migrations()
    engine.dispose()


run_migrations_online()
