"""Alembic environment for the reviewed PostgreSQL baseline."""

from __future__ import annotations

import os
from pathlib import Path

from alembic import context
from sqlalchemy import engine_from_config, pool

config = context.config
ROOT = Path(__file__).resolve().parents[3]
BASELINE = ROOT / "docs" / "initial-schema.sql"


def database_url() -> str:
    """Prefer the injected runtime URL over the local-dev ini default, in either URL form."""
    url = os.getenv("DATABASE_URL") or config.get_main_option("sqlalchemy.url")
    if url.startswith(("postgresql://", "postgres://", "postgresql+psycopg://")):
        return "postgresql+psycopg://" + url.split("://", 1)[1]
    return url


def run_migrations_offline() -> None:
    context.configure(
        url=database_url(),
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    # An operator may supply a transaction already containing verified data
    # backfill. Alembic then joins that transaction; it must not open/commit a
    # second connection between backfill and destructive payload migrations.
    provided = config.attributes.get("connection")
    if provided is not None:
        context.configure(connection=provided)
        with context.begin_transaction():
            context.run_migrations()
        return
    configuration = config.get_section(config.config_ini_section, {})
    configuration["sqlalchemy.url"] = database_url()
    connectable = engine_from_config(
        configuration,
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )
    with connectable.connect() as connection:
        context.configure(connection=connection)
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
