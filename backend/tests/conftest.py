"""Pytest configuration and shared fixtures."""

from __future__ import annotations

import os
from typing import AsyncGenerator
from unittest.mock import AsyncMock, patch

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

# Set a dummy key before importing app so the config validator passes
os.environ.setdefault("OPENAI_API_KEY", "sk-test-dummy-key-for-testing")

from app.core.database import Base, get_db
from app.main import app

_HERE = os.path.dirname(__file__)
os.makedirs(os.path.join(_HERE, "..", "data"), exist_ok=True)
_TEST_DB_PATH = os.path.abspath(os.path.join(_HERE, "..", "data", "test_db.db"))
TEST_DB_URL = f"sqlite+aiosqlite:///{_TEST_DB_PATH}"


@pytest_asyncio.fixture
async def _engine():
    """Create a fresh async engine per test."""
    engine = create_async_engine(TEST_DB_URL, echo=False)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield engine
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
    await engine.dispose()


@pytest_asyncio.fixture
async def db_session(_engine) -> AsyncGenerator[AsyncSession, None]:
    """Unit test DB session."""
    session_factory = async_sessionmaker(_engine, expire_on_commit=False)
    async with session_factory() as session:
        yield session


@pytest_asyncio.fixture
async def client(_engine) -> AsyncGenerator[AsyncClient, None]:
    """Integration test HTTP client using the test database."""
    session_factory = async_sessionmaker(_engine, expire_on_commit=False)

    async def override_get_db():
        async with session_factory() as session:
            yield session

    app.dependency_overrides[get_db] = override_get_db

    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as ac:
        yield ac

    app.dependency_overrides.clear()


# ---------------------------------------------------------------------------
# Mock LLM responses so tests run without a real API key
# ---------------------------------------------------------------------------

MOCK_INTERVIEW_REPLY = (
    "Thank you for that context. "
    "Could you tell me which industry your client operates in?"
)


@pytest.fixture(autouse=True)
def mock_llm():
    """Patch all LLM calls by default so tests do not require an active API key or network."""
    with patch(
        "app.services.llm_client.chat_completion",
        new_callable=AsyncMock,
        return_value=MOCK_INTERVIEW_REPLY,
    ) as mock_chat, patch(
        "app.services.llm_client.structured_extraction",
        new_callable=AsyncMock,
        return_value={},
    ) as mock_extract, patch(
        "app.services.extraction.structured_extraction",
        new_callable=AsyncMock,
        return_value={},
    ):
        yield {"chat": mock_chat, "extract": mock_extract}
