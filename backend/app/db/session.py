"""Async SQLAlchemy engine and session management (psycopg 3 + Neon pooler safe)."""

from __future__ import annotations

from collections.abc import AsyncGenerator

from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.config import get_settings

_engine: AsyncEngine | None = None
_session_factory: async_sessionmaker[AsyncSession] | None = None
_session_factory_override: async_sessionmaker[AsyncSession] | None = None


def set_session_factory_override(
    factory: async_sessionmaker[AsyncSession] | None,
) -> None:
    """Override the session factory (used by tests to isolate /mcp and /ready)."""
    global _session_factory_override
    _session_factory_override = factory


def create_engine_for_url(url: str) -> AsyncEngine:
    """Create an async engine tuned for Neon (PgBouncer/pooler compatible)."""
    return create_async_engine(
        url,
        echo=False,
        pool_pre_ping=True,
        pool_recycle=240,
        pool_size=5,
        max_overflow=10,
        # Avoid prepared statement cache issues behind Neon/PgBouncer transaction pooling.
        connect_args={"prepare_threshold": None},
    )


def get_engine() -> AsyncEngine:
    global _engine
    if _engine is None:
        settings = get_settings()
        _engine = create_engine_for_url(settings.database_url_async)
    return _engine


def get_session_factory() -> async_sessionmaker[AsyncSession]:
    global _session_factory
    if _session_factory_override is not None:
        return _session_factory_override
    if _session_factory is None:
        _session_factory = async_sessionmaker(
            bind=get_engine(),
            class_=AsyncSession,
            expire_on_commit=False,
            autoflush=False,
        )
    return _session_factory


async def get_db() -> AsyncGenerator[AsyncSession, None]:
    """FastAPI dependency yielding an async DB session."""
    factory = get_session_factory()
    async with factory() as session:
        yield session


async def dispose_engine() -> None:
    """Dispose the global engine cleanly on shutdown."""
    global _engine, _session_factory
    if _engine is not None:
        await _engine.dispose()
        _engine = None
        _session_factory = None
