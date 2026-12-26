"""FastAPI application entrypoint for Twiggy Genie (Phase 1)."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import text

from app.api.auth import router as auth_router
from app.api.eval_token import router as eval_token_router
from app.api.profile import router as profile_router
from app.config import configure_event_loop, get_settings
from app.db.session import dispose_engine, get_session_factory
from app.errors import register_exception_handlers

# Must run before async psycopg operations on Windows.
configure_event_loop()


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    yield
    await dispose_engine()


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title="Twiggy Genie API",
        version="0.1.0",
        lifespan=lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    register_exception_handlers(app)

    app.include_router(auth_router)
    app.include_router(eval_token_router)
    app.include_router(profile_router)

    @app.get("/health", tags=["ops"])
    async def health() -> dict[str, str]:
        """Liveness check — intentionally performs NO database query."""
        return {"status": "ok"}

    @app.get("/ready", tags=["ops"])
    async def ready() -> JSONResponse:
        """Readiness check — verifies connectivity to PostgreSQL."""
        try:
            factory = get_session_factory()
            async with factory() as session:
                await session.execute(text("SELECT 1"))
            return JSONResponse(status_code=200, content={"status": "ready"})
        except Exception as exc:
            return JSONResponse(
                status_code=503,
                content={"status": "not_ready", "detail": type(exc).__name__},
            )

    return app


app = create_app()
