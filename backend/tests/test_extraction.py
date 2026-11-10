"""Tests for context-aware extraction behaviour.

These tests mock the LLM to verify the extraction layer correctly
handles context-aware short answers, multi-field extraction,
declined topics and corrections.
"""

from __future__ import annotations

import pytest
from unittest.mock import AsyncMock, patch

pytestmark = pytest.mark.asyncio


async def test_short_answer_yes_resolves_with_context():
    """'yes' in response to a yes/no question should be extracted correctly."""
    with patch(
        "app.services.extraction.structured_extraction",
        new_callable=AsyncMock,
        return_value={"client_naming_permission": True},
    ):
        from app.services.extraction import extract_information

        result = await extract_information(
            user_message="yes",
            previous_question="Has the client given permission to be named publicly?",
            existing_project_data={},
            recent_history=[],
        )
    assert result.get("client_naming_permission") is True


async def test_declined_response_returns_sentinel():
    """'not applicable' should trigger a __declined__ sentinel."""
    with patch(
        "app.services.extraction.structured_extraction",
        new_callable=AsyncMock,
        return_value={"discovery_advice": "__declined__"},
    ):
        from app.services.extraction import extract_information

        result = await extract_information(
            user_message="not applicable",
            previous_question="Did Jaarvis provide discovery recommendations?",
            existing_project_data={},
            recent_history=[],
        )
    assert result.get("discovery_advice") == "__declined__"


async def test_multi_field_extraction():
    """A rich user answer should populate multiple fields at once."""
    with patch(
        "app.services.extraction.structured_extraction",
        new_callable=AsyncMock,
        return_value={
            "client_name": "Bapcor",
            "client_industry": "Automotive Parts",
            "client_geography": "Melbourne, Australia",
        },
    ):
        from app.services.extraction import extract_information

        result = await extract_information(
            user_message="The client is Bapcor, an automotive parts distributor based in Melbourne, Australia.",
            previous_question="Tell me about the client.",
            existing_project_data={},
            recent_history=[],
        )
    assert result.get("client_name") == "Bapcor"
    assert result.get("client_industry") == "Automotive Parts"
    assert result.get("client_geography") == "Melbourne, Australia"


async def test_correction_does_not_contaminate_other_fields():
    """A correction message targeting one field must not modify other fields."""
    existing = {
        "client_name": "Old Name",
        "client_industry": "Logistics",
        "solution_description": "Custom ERP",
    }

    with patch(
        "app.services.extraction.structured_extraction",
        new_callable=AsyncMock,
        return_value={"client_name": "New Correct Name"},
    ):
        from app.services.extraction import extract_corrections

        result = await extract_corrections(
            correction_message="Actually the client name is New Correct Name",
            checkpoint={},
            existing_project_data=existing,
        )

    assert result.get("client_name") == "New Correct Name"
    # Crucially: other fields must NOT appear in the result
    assert "client_industry" not in result
    assert "solution_description" not in result


async def test_skip_response_treated_as_decline():
    with patch(
        "app.services.extraction.structured_extraction",
        new_callable=AsyncMock,
        return_value={"client_feedback": "__declined__"},
    ):
        from app.services.extraction import extract_information

        result = await extract_information(
            user_message="skip",
            previous_question="Is there a client testimonial available?",
            existing_project_data={},
            recent_history=[],
        )
    assert result.get("client_feedback") == "__declined__"


async def test_extraction_does_not_fabricate():
    """When the LLM returns empty, extraction should return empty."""
    with patch(
        "app.services.extraction.structured_extraction",
        new_callable=AsyncMock,
        return_value={},
    ):
        from app.services.extraction import extract_information

        result = await extract_information(
            user_message="I'm not sure yet",
            previous_question="What technology did you use?",
            existing_project_data={},
            recent_history=[],
        )
    assert result == {}
