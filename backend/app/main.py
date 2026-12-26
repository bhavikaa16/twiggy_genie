"""FastAPI application entrypoint for Twiggy Genie (Phase 4: REST + /mcp + SPA)."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from sqlalchemy import text
from starlette.types import ASGIApp, Receive, Scope, Send

from app.api.auth import router as auth_router
from app.api.cart import router as cart_router
from app.api.catalog import router as catalog_router
from app.api.chat import router as chat_router
from app.api.context import router as context_router
from app.api.eval_token import router as eval_token_router
from app.api.orders import router as orders_router
from app.api.profile import router as profile_router
from app.config import REPO_ROOT, configure_event_loop, get_settings
from app.db.session import dispose_engine, get_session_factory
from app.errors import register_exception_handlers
from app.mcp_server.server import build_mcp_app

# Must run before async psycopg operations on Windows.
configure_event_loop()

FRONTEND_DIST = REPO_ROOT / "frontend" / "dist"


def _is_reserved_path(path: str) -> bool:
    clean = path.lstrip("/")
    if clean in {"api", "mcp", "health", "ready", "docs", "redoc", "openapi.json"}:
        return True
    return clean.startswith(("api/", "mcp/"))


def _make_mcp_and_spa_app(protected_mcp_app: ASGIApp) -> ASGIApp:
    """Route /mcp (all methods, no 307) to MCP and non-reserved GETs to Vite SPA."""
    dist_resolved = FRONTEND_DIST.resolve() if FRONTEND_DIST.is_dir() else None
    index_html = dist_resolved / "index.html" if dist_resolved else None

    async def combined(scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http":
            path = scope.get("path") or "/"
            method = (scope.get("method") or "GET").upper()
            clean = path.lstrip("/")

            # Always delegate /mcp (GET, POST, DELETE, OPTIONS) directly to MCP.
            if clean == "mcp" or clean.startswith("mcp/"):
                await protected_mcp_app(scope, receive, send)
                return

            # Serve built SPA static assets and index.html fallback for non-reserved GETs.
            if (
                method in {"GET", "HEAD"}
                and dist_resolved is not None
                and index_html is not None
                and not _is_reserved_path(path)
            ):
                if clean:
                    candidate = (dist_resolved / clean).resolve()
                    if (
                        candidate.is_file()
                        and candidate.is_relative_to(dist_resolved)
                    ):
                        resp = FileResponse(candidate)
                        await resp(scope, receive, send)
                        return
                if index_html.is_file():
                    resp = FileResponse(index_html)
                    await resp(scope, receive, send)
                    return

        await protected_mcp_app(scope, receive, send)

    return combined


def create_app() -> FastAPI:
    settings = get_settings()
    # Must call build_mcp_app() (which invokes streamable_http_app()) before
    # entering lifespan so mcp_server.session_manager is initialized.
    mcp_server, protected_mcp_app = build_mcp_app()

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        async with mcp_server.session_manager.run():
            yield
        await dispose_engine()

    app = FastAPI(
        title="Twiggy Genie API",
        version="0.4.0",
        lifespan=lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=["Mcp-Session-Id"],
    )

    register_exception_handlers(app)

    app.include_router(auth_router)
    app.include_router(eval_token_router)
    app.include_router(profile_router)
    app.include_router(catalog_router)
    app.include_router(cart_router)
    app.include_router(orders_router)
    app.include_router(chat_router)
    app.include_router(context_router)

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

    # Mount combined MCP + SPA handler at "/" AFTER all REST routes so:
    # - /api/*, /health, /ready hit FastAPI directly
    # - /mcp handles GET/POST/DELETE/OPTIONS with NO trailing-slash 307 redirect
    # - non-reserved GETs serve frontend/dist static assets or SPA index.html
    app.mount("/", _make_mcp_and_spa_app(protected_mcp_app))

    return app


app = create_app()
