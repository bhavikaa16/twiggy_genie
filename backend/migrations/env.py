"""Alembic migration environment (async psycopg 3 + Windows selector loop safe)."""

from __future__ import annotations

import asyncio
from logging.config import fileConfig

from alembic import context
from sqlalchemy import pool
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import async_engine_from_config

from app.config import configure_event_loop, get_settings
from app.db.models import Base

configure_event_loop()

config = context.config
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

# Use caller-provided sqlalchemy.url (e.g. pytest targeting TEST_DATABASE_URL),
# otherwise fall back to DATABASE_URL_DIRECT (or DATABASE_URL).
# ConfigParser treats '%' as interpolation syntax, so escape it cleanly.
existing_url = config.get_main_option("sqlalchemy.url")
if not existing_url:
    settings = get_settings()
    config.set_main_option(
        "sqlalchemy.url", settings.database_url_direct_async.replace("%", "%%")
    )

target_metadata = Base.metadata


def run_migrations_offline() -> None:
    """Run migrations in 'offline' mode."""
    url = config.get_main_option("sqlalchemy.url")
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        compare_type=True,
    )
    with context.begin_transaction():
        context.run_migrations()


def do_run_migrations(connection: Connection) -> None:
    context.configure(
        connection=connection,
        target_metadata=target_metadata,
        compare_type=True,
    )
    with context.begin_transaction():
        context.run_migrations()


async def run_async_migrations() -> None:
    connectable = async_engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )
    async with connectable.connect() as connection:
        await connection.run_sync(do_run_migrations)
    await connectable.dispose()


def run_migrations_online() -> None:
    asyncio.run(run_async_migrations())


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
