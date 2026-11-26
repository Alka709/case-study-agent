"""Async SQLAlchemy database setup."""

from __future__ import annotations

import os
from pathlib import Path

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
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


settings = get_settings()
_ensure_data_dir(settings.database_url)

engine = create_async_engine(settings.database_url, echo=False)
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
        await conn.run_sync(_run_migrations)
