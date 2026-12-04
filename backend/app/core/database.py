"""Async SQLAlchemy database setup."""

from __future__ import annotations

import os
from pathlib import Path

from sqlalchemy import event
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase

from app.core.config import get_settings


def _ensure_data_dir(url: str) -> None:
    """Create the SQLite parent directory if it does not exist."""
    if url.startswith("sqlite"):
        # Extract the file path from the URL (strip scheme and slashes)
        raw = url.replace("sqlite+aiosqlite:///", "")
        if raw and not raw.startswith(":"):
            p = Path(raw)
            p.parent.mkdir(parents=True, exist_ok=True)


def configure_sqlite_engine(target_engine: AsyncEngine) -> None:
    """Attach concurrency-safe SQLite PRAGMAs (WAL + busy_timeout) to an async engine."""
    @event.listens_for(target_engine.sync_engine, "connect")
    def _set_sqlite_pragmas(dbapi_conn, _connection_record) -> None:
        cursor = dbapi_conn.cursor()
        try:
            cursor.execute("PRAGMA journal_mode=WAL")
            cursor.execute("PRAGMA synchronous=NORMAL")
            cursor.execute("PRAGMA busy_timeout=15000")
            cursor.execute("PRAGMA foreign_keys=ON")
        finally:
            cursor.close()


def create_configured_engine(url: str) -> AsyncEngine:
    """Create an async SQLAlchemy engine configured for SQLite concurrency or Postgres."""
    is_sqlite = url.startswith("sqlite")
    kwargs: dict = {"echo": False}
    if is_sqlite:
        kwargs["connect_args"] = {"timeout": 30}
    created = create_async_engine(url, **kwargs)
    if is_sqlite:
        configure_sqlite_engine(created)
    return created


settings = get_settings()
_ensure_data_dir(settings.database_url)

engine = create_configured_engine(settings.database_url)
AsyncSessionLocal = async_sessionmaker(engine, expire_on_commit=False)


class Base(DeclarativeBase):
    pass


async def get_db() -> AsyncSession:  # type: ignore[override]
    async with AsyncSessionLocal() as session:
        yield session


def _run_migrations(sync_conn) -> None:
    """Run lightweight schema migrations for existing SQLite tables."""
    from sqlalchemy import text
    try:
        result = sync_conn.execute(text("PRAGMA table_info(case_study_sessions)"))
        existing_cols = {row[1] for row in result.fetchall()}
        if existing_cols:
            if "seo_assessment" not in existing_cols:
                sync_conn.execute(text("ALTER TABLE case_study_sessions ADD COLUMN seo_assessment JSON"))
            if "traditional_seo_assessment" not in existing_cols:
                sync_conn.execute(text("ALTER TABLE case_study_sessions ADD COLUMN traditional_seo_assessment JSON"))
            if "custom_template" not in existing_cols:
                sync_conn.execute(text("ALTER TABLE case_study_sessions ADD COLUMN custom_template TEXT"))
            if "draft_history" not in existing_cols:
                sync_conn.execute(text("ALTER TABLE case_study_sessions ADD COLUMN draft_history JSON"))
    except Exception:
        pass


async def init_db() -> None:
    """Create all tables on startup and apply migrations."""
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
        if settings.database_url.startswith("sqlite"):
            await conn.run_sync(_run_migrations)
