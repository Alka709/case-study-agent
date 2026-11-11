"""Tests for context-aware extraction behaviour.

Covers:
- Short-answer resolution in the normal interview path
- Multi-field extraction
- Declined / N/A sentinel handling
- Correction field isolation (single-field targeting)
- Instruction text rejection in extract_corrections
- No-op correction rejection (unchanged value)
- Technology stack normalisation and merging
- Fabrication prevention
"""

from __future__ import annotations

import pytest
from unittest.mock import AsyncMock, patch

pytestmark = pytest.mark.asyncio


# ---------------------------------------------------------------------------
# Normal interview extraction
# ---------------------------------------------------------------------------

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
    """'not applicable' should return a __declined__ sentinel."""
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


# ---------------------------------------------------------------------------
# Correction extraction — field isolation
# ---------------------------------------------------------------------------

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
    assert "client_industry" not in result
    assert "solution_description" not in result


async def test_correction_rejects_instruction_text_as_field_value():
    """Values that are meta-instructions must be rejected, not stored as facts."""
    existing = {
        "business_challenge": "Some challenge",
        "solution_description": "Some solution",
        "results_quantitative": "50% faster",
    }

    with patch(
        "app.services.extraction.structured_extraction",
        new_callable=AsyncMock,
        return_value={
            "business_challenge": "Keep Challenge, Solution and Results strictly separate",
        },
    ):
        from app.services.extraction import extract_corrections

        result = await extract_corrections(
            correction_message="Keep Challenge, Solution and Results strictly separate",
            checkpoint={},
            existing_project_data=existing,
        )

    # The instruction must NOT be stored as the business_challenge value
    assert "business_challenge" not in result


async def test_correction_rejects_full_correction_message_as_value():
    """When a field value equals the entire correction message, reject it."""
    existing = {"client_name": "Acme"}
    correction_msg = "Actually the client is now called New Corp"

    with patch(
        "app.services.extraction.structured_extraction",
        new_callable=AsyncMock,
        return_value={
            "client_name": "New Corp",
            "solution_description": correction_msg,
        },
    ):
        from app.services.extraction import extract_corrections

        result = await extract_corrections(
            correction_message=correction_msg,
            checkpoint={},
            existing_project_data=existing,
        )

    assert result.get("client_name") == "New Corp"
    assert "solution_description" not in result


async def test_correction_rejects_no_op_unchanged_value():
    """If the 'corrected' value is identical to what is already stored, skip it."""
    existing = {
        "client_industry": "Logistics",
        "client_name": "Acme",
    }

    with patch(
        "app.services.extraction.structured_extraction",
        new_callable=AsyncMock,
        return_value={
            "client_name": "Acme Updated",
            "client_industry": "Logistics",  # unchanged — should be skipped
        },
    ):
        from app.services.extraction import extract_corrections

        result = await extract_corrections(
            correction_message="The client name is Acme Updated",
            checkpoint={},
            existing_project_data=existing,
        )

    assert result.get("client_name") == "Acme Updated"
    assert "client_industry" not in result


async def test_correction_uses_checkpoint_field_scope():
    """extract_corrections passes checkpoint field names (not values) to narrow scope."""
    checkpoint = {
        "verified": {"project_name": {"value": "Alpha"}},
        "unverified": {
            "client_name": {"value": "Old Name"},
            "client_industry": {"value": "Retail"},
        },
    }
    existing = {
        "project_name": "Alpha",
        "client_name": "Old Name",
        "client_industry": "Retail",
    }

    with patch(
        "app.services.extraction.structured_extraction",
        new_callable=AsyncMock,
        return_value={"client_name": "New Name"},
    ) as mock_extract:
        from app.services.extraction import extract_corrections

        await extract_corrections(
            correction_message="The client name should be New Name",
            checkpoint=checkpoint,
            existing_project_data=existing,
        )

    mock_extract.assert_called_once()
    call_prompt = mock_extract.call_args[0][0]
    # Field values must NOT appear in the extraction prompt (prevents re-emission)
    assert "Old Name" not in call_prompt
    # Field names should appear as a scope reference
    assert "client_name" in call_prompt

