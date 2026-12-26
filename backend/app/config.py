"""Application configuration and environment safeguards."""

from __future__ import annotations

import asyncio
import sys
from functools import lru_cache
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

REPO_ROOT = Path(__file__).resolve().parents[2]
ENV_FILE = REPO_ROOT / ".env"


def configure_event_loop() -> None:
    """Use SelectorEventLoop on Windows so psycopg 3 async works cleanly."""
    if sys.platform == "win32":
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())


def normalize_database_url(url: str) -> str:
    """Normalize postgres:// or postgresql:// URLs to postgresql+psycopg://."""
    raw = (url or "").strip()
    if not raw:
        raise ValueError("Database URL must not be empty")

    if raw.startswith("postgres://"):
        raw = "postgresql+psycopg://" + raw[len("postgres://") :]
    elif raw.startswith("postgresql://"):
        raw = "postgresql+psycopg://" + raw[len("postgresql://") :]
    elif raw.startswith("postgresql+psycopg://"):
        pass
    elif raw.startswith("postgresql+"):
        # Replace any other SQLAlchemy Postgres driver (e.g. asyncpg) with psycopg.
        _, rest = raw.split("://", 1)
        raw = f"postgresql+psycopg://{rest}"

    # Strip pgbouncer=true if present; psycopg handles server-side params cleanly,
    # while SQLAlchemy/psycopg doesn't use Prisma's pgbouncer query flag.
    parts = urlsplit(raw)
    if parts.query:
        query_items = [
            (k, v)
            for k, v in parse_qsl(parts.query, keep_blank_values=True)
            if k.lower() != "pgbouncer"
        ]
        raw = urlunsplit(
            (parts.scheme, parts.netloc, parts.path, urlencode(query_items), parts.fragment)
        )
    return raw


class Settings(BaseSettings):
    """Settings loaded from environment variables and repo-root .env."""

    model_config = SettingsConfigDict(
        env_file=str(ENV_FILE) if ENV_FILE.exists() else None,
        env_file_encoding="utf-8",
        extra="ignore",
    )

    database_url: str = Field(..., alias="DATABASE_URL")
    database_url_direct: str | None = Field(default=None, alias="DATABASE_URL_DIRECT")
    test_database_url: str | None = Field(default=None, alias="TEST_DATABASE_URL")

    jwt_secret: str = Field(..., alias="JWT_SECRET")
    jwt_algorithm: str = Field(default="HS256", alias="JWT_ALGORITHM")
    jwt_expire_days: int = Field(default=7, alias="JWT_EXPIRE_DAYS")

    public_host: str = Field(default="localhost:8000", alias="PUBLIC_HOST")
    cors_origins: str = Field(
        default="http://localhost:5173,http://localhost:8000",
        alias="CORS_ORIGINS",
    )
    sim_speed: float = Field(default=1.0, alias="SIM_SPEED")
    budget_confirm_on_default: bool = Field(
        default=True, alias="BUDGET_CONFIRM_ON_DEFAULT"
    )
    eval_token_rate_limit_per_min: int = Field(
        default=30, alias="EVAL_TOKEN_RATE_LIMIT_PER_MIN"
    )

    gemini_api_key: str | None = Field(default=None, alias="GEMINI_API_KEY")
    llm_provider: str = Field(default="gemini", alias="LLM_PROVIDER")
    llm_model: str = Field(default="gemini-3.5-flash-lite", alias="LLM_MODEL")
    llm_fallback_model: str = Field(
        default="gemini-3.1-flash-lite", alias="LLM_FALLBACK_MODEL"
    )
    llm_min_interval_seconds: float = Field(
        default=6.0, alias="LLM_MIN_INTERVAL_SECONDS"
    )

    data_dir: Path = Field(default=REPO_ROOT / "data", alias="DATA_DIR")

    @property
    def database_url_async(self) -> str:
        return normalize_database_url(self.database_url)

    @property
    def database_url_direct_async(self) -> str:
        return normalize_database_url(self.database_url_direct or self.database_url)

    @property
    def test_database_url_async(self) -> str | None:
        if not self.test_database_url:
            return None
        return normalize_database_url(self.test_database_url)

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
