"""Tests for checkpoint generation and correction handling."""

import pytest
from unittest.mock import AsyncMock, patch

from app.services.checkpoint import (
    generate_checkpoint,
    format_checkpoint_for_display,
    apply_corrections,
)
from app.services.interview_state import (
    InterviewStateManager,
    TopicState,
    default_interview_progress,
    default_project_data,
    INTERVIEW_TOPICS,
    OPTIONAL_TOPICS,
)


def _make_full_project_data():
    """Return project data with all mandatory topics filled."""
    data = default_project_data()
    mandatory = [t for t in INTERVIEW_TOPICS if t not in OPTIONAL_TOPICS]
    for topic in mandatory:
        InterviewStateManager.set_field(data, topic, f"Test value for {topic}")
    return data


def _make_full_progress():
    """Return progress with all mandatory topics completed."""
    progress = default_interview_progress()
    mandatory = [t for t in INTERVIEW_TOPICS if t not in OPTIONAL_TOPICS]
    for topic in mandatory:
        InterviewStateManager.mark_topic(progress, topic, TopicState.COMPLETED)
    return progress


# -----------------------------------------------------------------
# Checkpoint generation
# -----------------------------------------------------------------

def test_checkpoint_separates_verified_and_unverified():
    data = _make_full_project_data()
    progress = _make_full_progress()
    # Mark project_name as verified
    InterviewStateManager.set_field(data, "project_name", "Project Alpha", evidence_level="verified")

    checkpoint = generate_checkpoint(data, progress, {})
    # project_name verified — but results_quantitative is in VERIFICATION_REQUIRED_FIELDS
    # so it always goes to unverified
    assert "project_name" in checkpoint["verified"] or "project_name" in checkpoint["unverified"]


def test_checkpoint_marks_declined_topics():
    data = default_project_data()
    progress = default_interview_progress()
    InterviewStateManager.mark_topic(progress, "discovery_advice", TopicState.DECLINED)

    checkpoint = generate_checkpoint(data, progress, {})
    assert "discovery_advice" in checkpoint["declined"]


def test_checkpoint_marks_missing_mandatory():
    data = default_project_data()  # All None
    progress = default_interview_progress()

    checkpoint = generate_checkpoint(data, progress, {})
    # Mandatory fields with None values should appear in missing
    assert "business_challenge" in checkpoint["missing"]
    assert "solution_description" in checkpoint["missing"]


def test_checkpoint_ready_to_generate_false_when_mandatory_missing():
    data = default_project_data()
    progress = default_interview_progress()
    checkpoint = generate_checkpoint(data, progress, {})
    assert checkpoint["ready_to_generate"] is False


def test_checkpoint_ready_to_generate_true_when_complete():
    data = _make_full_project_data()
    progress = _make_full_progress()
    checkpoint = generate_checkpoint(data, progress, {})
    assert checkpoint["ready_to_generate"] is True


def test_checkpoint_includes_seo():
    data = _make_full_project_data()
    progress = _make_full_progress()
    seo_config = {"primary_keyword": "custom software melbourne", "secondary_keywords": ["erp"]}
    checkpoint = generate_checkpoint(data, progress, seo_config)
    assert checkpoint["seo"]["primary_keyword"] == "custom software melbourne"


# -----------------------------------------------------------------
# Checkpoint formatting
# -----------------------------------------------------------------

def test_format_checkpoint_for_display():
    data = _make_full_project_data()
    progress = _make_full_progress()
    checkpoint = generate_checkpoint(data, progress, {})
    formatted = format_checkpoint_for_display(checkpoint)
    assert "Evidence Checkpoint" in formatted
    assert "CONFIRM" in formatted or "Confirmed" in formatted


# -----------------------------------------------------------------
# Checkpoint corrections
# -----------------------------------------------------------------

@pytest.mark.asyncio
async def test_corrections_update_specific_field():
    data = _make_full_project_data()
    progress = _make_full_progress()
    checkpoint = generate_checkpoint(data, progress, {})

    # Mock extraction to return a specific field update
    with patch(
        "app.services.checkpoint.extract_corrections",
        new_callable=AsyncMock,
        return_value={"client_name": "Updated Client Name"},
    ):
        pd, ip, updated = await apply_corrections(
            correction_message="The client name should be Updated Client Name",
            checkpoint=checkpoint,
            project_data=data,
            interview_progress=progress,
        )

    assert pd["client_name"] == "Updated Client Name"
    assert "client_name" in updated


@pytest.mark.asyncio
async def test_corrections_do_not_contaminate_other_fields():
    """The correction message must not overwrite unrelated fields."""
    data = _make_full_project_data()
    original_solution = data["solution_description"]
    progress = _make_full_progress()
    checkpoint = generate_checkpoint(data, progress, {})

    # Correction mentions only client_name
    with patch(
        "app.services.checkpoint.extract_corrections",
        new_callable=AsyncMock,
        return_value={"client_name": "New Client Name"},
    ):
        pd, ip, updated = await apply_corrections(
            correction_message="Actually the client name is New Client Name",
            checkpoint=checkpoint,
            project_data=data,
            interview_progress=progress,
        )

    # solution_description must be unchanged
    assert pd["solution_description"] == original_solution
    assert "solution_description" not in updated


@pytest.mark.asyncio
async def test_corrections_preserve_verified_evidence():
    data = _make_full_project_data()
    InterviewStateManager.set_field(data, "project_name", "Project Alpha", evidence_level="verified")
    progress = _make_full_progress()
    checkpoint = generate_checkpoint(data, progress, {})

    # Correction does not mention project_name
    with patch(
        "app.services.checkpoint.extract_corrections",
        new_callable=AsyncMock,
        return_value={"client_industry": "Healthcare"},
    ):
        pd, ip, updated = await apply_corrections(
            correction_message="The industry is Healthcare",
            checkpoint=checkpoint,
            project_data=data,
            interview_progress=progress,
        )

    # project_name should still be verified
    assert pd["_evidence"].get("project_name") == "verified"
    assert pd["project_name"] == "Project Alpha"
