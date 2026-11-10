"""Integration tests for the session API endpoints."""

from __future__ import annotations

import pytest
from unittest.mock import AsyncMock, patch

pytestmark = pytest.mark.asyncio


@pytest.fixture(autouse=True)
def mock_llm_for_api():
    """Auto-mock all LLM calls for all API tests in this file."""
    with patch(
        "openai.resources.chat.completions.AsyncCompletions.create",
        new_callable=AsyncMock,
    ) as mock_create:
        # Build a minimal mock response object
        mock_choice = AsyncMock()
        mock_choice.message.content = "Welcome! What is the working name of this project?"
        mock_response = AsyncMock()
        mock_response.choices = [mock_choice]
        mock_create.return_value = mock_response
        yield mock_create


async def test_create_session(client):
    response = await client.post("/api/v1/sessions/", json={"title": "Test Project"})
    assert response.status_code == 201
    data = response.json()
    assert "session" in data
    assert data["session"]["title"] == "Test Project"
    assert data["session"]["workflow_state"] == "interviewing"
    assert "greeting" in data


async def test_list_sessions(client):
    await client.post("/api/v1/sessions/", json={"title": "Session 1"})
    await client.post("/api/v1/sessions/", json={"title": "Session 2"})
    response = await client.get("/api/v1/sessions/")
    assert response.status_code == 200
    data = response.json()
    assert len(data["sessions"]) >= 2


async def test_get_session_not_found(client):
    response = await client.get("/api/v1/sessions/nonexistent-id")
    assert response.status_code == 404


async def test_get_session_returns_state(client):
    create_resp = await client.post("/api/v1/sessions/", json={"title": "State Test"})
    session_id = create_resp.json()["session"]["id"]

    response = await client.get(f"/api/v1/sessions/{session_id}")
    assert response.status_code == 200
    data = response.json()
    assert data["workflow_state"] == "interviewing"
    assert "conversation_history" in data
    assert "project_data" in data


async def test_send_message_returns_reply(client):
    with patch(
        "openai.resources.chat.completions.AsyncCompletions.create",
        new_callable=AsyncMock,
    ) as mock_create:
        mock_choice = AsyncMock()
        mock_choice.message.content = '{"project_name": "Alpha Project"}'
        mock_response = AsyncMock()
        mock_response.choices = [mock_choice]
        mock_create.return_value = mock_response

        create_resp = await client.post("/api/v1/sessions/", json={"title": "Msg Test"})
        session_id = create_resp.json()["session"]["id"]

        response = await client.post(
            f"/api/v1/sessions/{session_id}/messages/",
            json={"message": "The project is called Alpha Project"},
        )
    assert response.status_code == 200
    data = response.json()
    assert "reply" in data
    assert len(data["reply"]) > 0


async def test_send_empty_message_returns_400(client):
    create_resp = await client.post("/api/v1/sessions/", json={"title": "Empty Test"})
    session_id = create_resp.json()["session"]["id"]

    response = await client.post(
        f"/api/v1/sessions/{session_id}/messages/",
        json={"message": ""},
    )
    assert response.status_code == 400


async def test_delete_session(client):
    create_resp = await client.post("/api/v1/sessions/", json={"title": "To Delete"})
    session_id = create_resp.json()["session"]["id"]

    del_resp = await client.delete(f"/api/v1/sessions/{session_id}")
    assert del_resp.status_code == 200

    get_resp = await client.get(f"/api/v1/sessions/{session_id}")
    assert get_resp.status_code == 404


async def test_update_session_title(client):
    create_resp = await client.post("/api/v1/sessions/", json={"title": "Old Title"})
    session_id = create_resp.json()["session"]["id"]

    response = await client.patch(
        f"/api/v1/sessions/{session_id}/title",
        json={"title": "New Title"},
    )
    assert response.status_code == 200
    assert response.json()["title"] == "New Title"


async def test_health_endpoint(client):
    response = await client.get("/health")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"
