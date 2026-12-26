"""Shared pytest fixtures and safety guard against running tests on prod/dev DB."""

from __future__ import annotations

from collections.abc import AsyncGenerator
from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete, pool
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.api.eval_token import reset_rate_limiter
from app.config import configure_event_loop, get_settings, normalize_database_url
from app.db.models import Base, User
from app.db.session import get_db, set_session_factory_override
from app.main import create_app

configure_event_loop()


def _resolve_test_db_url() -> str:
    settings = get_settings()
    if not settings.test_database_url:
        raise RuntimeError(
            "TEST_DATABASE_URL is not set. Refusing to run tests without a dedicated test database."
        )
    test_url = normalize_database_url(settings.test_database_url)
    app_url = normalize_database_url(settings.database_url)
    if test_url == app_url:
        raise RuntimeError(
            "Refusing to run tests: TEST_DATABASE_URL must not equal DATABASE_URL."
        )
    if settings.database_url_direct:
        direct_url = normalize_database_url(settings.database_url_direct)
        if test_url == direct_url:
            raise RuntimeError(
                "Refusing to run tests: TEST_DATABASE_URL must not equal DATABASE_URL_DIRECT."
            )
    return test_url


_VALIDATED_TEST_DB_URL: str | None = None


def pytest_configure(config: pytest.Config) -> None:
    """Fail fast before any test runs if TEST_DATABASE_URL is missing or unsafe."""
    global _VALIDATED_TEST_DB_URL
    configure_event_loop()
    _VALIDATED_TEST_DB_URL = _resolve_test_db_url()


@pytest.fixture(scope="session")
def test_db_url() -> str:
    return _VALIDATED_TEST_DB_URL or _resolve_test_db_url()


@pytest.fixture(scope="session")
def _run_migrations(test_db_url: str) -> None:
    """Run Alembic migrations once against TEST_DATABASE_URL."""
    from alembic import command
    from alembic.config import Config

    backend_dir = Path(__file__).resolve().parents[1]
    alembic_cfg = Config(str(backend_dir / "alembic.ini"))
    alembic_cfg.set_main_option("script_location", str(backend_dir / "migrations"))
    alembic_cfg.set_main_option("sqlalchemy.url", test_db_url.replace("%", "%%"))
    command.upgrade(alembic_cfg, "head")


@pytest.fixture
async def db_engine(test_db_url: str, _run_migrations: None) -> AsyncGenerator[AsyncEngine, None]:
    """Function-scoped async engine with NullPool for clean event-loop isolation on Windows."""
    engine = create_async_engine(
        test_db_url,
        poolclass=pool.NullPool,
        connect_args={"prepare_threshold": None},
    )
    try:
        yield engine
    finally:
        await engine.dispose()


@pytest.fixture
async def db_session(db_engine: AsyncEngine) -> AsyncGenerator[AsyncSession, None]:
    factory = async_sessionmaker(
        bind=db_engine,
        class_=AsyncSession,
        expire_on_commit=False,
        autoflush=False,
    )
    async with factory() as session:
        yield session


@pytest.fixture
async def client(db_engine: AsyncEngine) -> AsyncGenerator[AsyncClient, None]:
    reset_rate_limiter()
    app = create_app()
    factory = async_sessionmaker(
        bind=db_engine,
        class_=AsyncSession,
        expire_on_commit=False,
        autoflush=False,
    )

    async def _override_get_db() -> AsyncGenerator[AsyncSession, None]:
        async with factory() as session:
            yield session

    app.dependency_overrides[get_db] = _override_get_db
    set_session_factory_override(factory)

    import asyncio

    ready = asyncio.Event()
    stop = asyncio.Event()
    startup_error: list[BaseException] = []

    async def _run_lifespan() -> None:
        try:
            async with app.router.lifespan_context(app):
                ready.set()
                await stop.wait()
        except BaseException as exc:
            startup_error.append(exc)
            ready.set()

    # Keep lifespan __aenter__ and __aexit__ inside the exact same asyncio task
    # so anyio cancel scopes used by MCP's session manager exit cleanly.
    lifespan_task = asyncio.create_task(_run_lifespan())
    await ready.wait()
    if startup_error:
        raise startup_error[0]

    try:
        async with AsyncClient(
            transport=ASGITransport(app=app),
            base_url="http://testserver",
        ) as ac:
            yield ac
    finally:
        stop.set()
        await lifespan_task

    set_session_factory_override(None)
    app.dependency_overrides.clear()
    reset_rate_limiter()


@pytest.fixture
async def cleanup_emails(db_session: AsyncSession) -> AsyncGenerator[list[str], None]:
    emails: list[str] = []
    yield emails
    if emails:
        await db_session.execute(delete(User).where(User.email.in_(emails)))
        await db_session.commit()


# Keep Base imported for schema introspection if tests need it.
__all__ = ["Base"]
