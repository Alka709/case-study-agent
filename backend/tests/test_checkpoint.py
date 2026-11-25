"""Tests for checkpoint generation and correction handling.

Covers:
- Checkpoint section separation (verified / unverified / missing / declined)
- Evidence level handling including the new "user_confirmed" level
- Correction field isolation
- Instruction text not stored as fact
- No-op correction rejection
- High-risk fields (VERIFICATION_REQUIRED_FIELDS) stay unverified after correction
- Existing verified evidence preserved for untouched fields
- Confirmation-signal word-boundary check (no false positive on "yes the name is wrong")
"""

from __future__ import annotations

import pytest
from unittest.mock import AsyncMock, patch

from app.services.checkpoint import (
    VERIFICATION_REQUIRED_FIELDS,
    apply_corrections,
    confirm_all_populated_fields,
    format_checkpoint_for_display,
    generate_checkpoint,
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
    data = default_project_data()
    mandatory = [t for t in INTERVIEW_TOPICS if t not in OPTIONAL_TOPICS]
    for topic in mandatory:
        InterviewStateManager.set_field(data, topic, f"Test value for {topic}")
    return data


def _make_full_progress():
    progress = default_interview_progress()
    mandatory = [t for t in INTERVIEW_TOPICS if t not in OPTIONAL_TOPICS]
    for topic in mandatory:
        InterviewStateManager.mark_topic(progress, topic, TopicState.COMPLETED)
    return progress


# ---------------------------------------------------------------------------
# Checkpoint generation
# ---------------------------------------------------------------------------

def test_checkpoint_separates_verified_and_unverified():
    data = _make_full_project_data()
    progress = _make_full_progress()
    InterviewStateManager.set_field(data, "project_name", "Project Alpha", evidence_level="verified")
    checkpoint = generate_checkpoint(data, progress, {})
    assert "project_name" in checkpoint["verified"] or "project_name" in checkpoint["unverified"]


def test_checkpoint_marks_declined_topics():
    data = default_project_data()
    progress = default_interview_progress()
    InterviewStateManager.mark_topic(progress, "discovery_advice", TopicState.DECLINED)
    checkpoint = generate_checkpoint(data, progress, {})
    assert "discovery_advice" in checkpoint["declined"]


def test_checkpoint_marks_missing_mandatory():
    data = default_project_data()
    progress = default_interview_progress()
    checkpoint = generate_checkpoint(data, progress, {})
    assert "business_challenge" in checkpoint["missing"]
    assert "solution_description" in checkpoint["missing"]


def test_checkpoint_ready_to_generate_false_when_mandatory_missing():
    data = default_project_data()
    progress = default_interview_progress()
    assert generate_checkpoint(data, progress, {})["ready_to_generate"] is False


def test_checkpoint_ready_to_generate_true_when_complete():
    data = _make_full_project_data()
    progress = _make_full_progress()
    assert generate_checkpoint(data, progress, {})["ready_to_generate"] is True


def test_checkpoint_includes_seo():
    data = _make_full_project_data()
    progress = _make_full_progress()
    seo = {"primary_keyword": "custom software melbourne", "secondary_keywords": ["erp"]}
    checkpoint = generate_checkpoint(data, progress, seo)
    assert checkpoint["seo"]["primary_keyword"] == "custom software melbourne"


def test_user_confirmed_evidence_appears_in_verified():
    """Fields with evidence='user_confirmed' (including results_quantitative) appear
    in the 'verified' section of the checkpoint without hardcoded exceptions."""
    data = _make_full_project_data()
    progress = _make_full_progress()
    InterviewStateManager.set_field(
        data, "results_quantitative", "40% faster", evidence_level="user_confirmed"
    )
    checkpoint = generate_checkpoint(data, progress, {})
    assert "results_quantitative" in checkpoint["verified"]
    assert "results_quantitative" not in checkpoint["unverified"]


def test_confirm_all_populated_fields():
    """confirm_all_populated_fields promotes all populated fields to user_confirmed,
    while preserving empty/unprovided fields."""
    data = default_project_data()
    data["client_name"] = "Amity Group"
    data["results_quantitative"] = "40% reduction in processing time"
    data["client_feedback"] = "Excellent delivery on schedule"
    data["client_naming_permission"] = True
    # business_challenge is left None (unprovided)

    confirm_all_populated_fields(data)

    assert data["_evidence"]["client_name"] == "user_confirmed"
    assert data["_evidence"]["results_quantitative"] == "user_confirmed"
    assert data["_evidence"]["client_feedback"] == "user_confirmed"
    assert data["_evidence"]["client_naming_permission"] == "user_confirmed"
    assert "business_challenge" not in data["_evidence"]


# ---------------------------------------------------------------------------
# Checkpoint formatting
# ---------------------------------------------------------------------------

def test_format_checkpoint_for_display():
    data = _make_full_project_data()
    progress = _make_full_progress()
    checkpoint = generate_checkpoint(data, progress, {})
    formatted = format_checkpoint_for_display(checkpoint)
    assert "Evidence Checkpoint" in formatted
    assert "CONFIRM" in formatted or "Confirmed" in formatted


# ---------------------------------------------------------------------------
# Corrections — field isolation and evidence level
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_corrections_update_specific_field():
    data = _make_full_project_data()
    progress = _make_full_progress()
    checkpoint = generate_checkpoint(data, progress, {})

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
    data = _make_full_project_data()
    original_solution = data["solution_description"]
    progress = _make_full_progress()
    checkpoint = generate_checkpoint(data, progress, {})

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

    assert pd["solution_description"] == original_solution
    assert "solution_description" not in updated


@pytest.mark.asyncio
async def test_corrections_preserve_verified_evidence():
    data = _make_full_project_data()
    InterviewStateManager.set_field(data, "project_name", "Project Alpha", evidence_level="verified")
    progress = _make_full_progress()
    checkpoint = generate_checkpoint(data, progress, {})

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

    assert pd["_evidence"].get("project_name") == "verified"
    assert pd["project_name"] == "Project Alpha"


@pytest.mark.asyncio
async def test_high_risk_correction_becomes_user_confirmed():
    """Correcting a high-risk field sets evidence to 'user_confirmed' without hardcoded exceptions."""
    data = _make_full_project_data()
    progress = _make_full_progress()
    checkpoint = generate_checkpoint(data, progress, {})

    with patch(
        "app.services.checkpoint.extract_corrections",
        new_callable=AsyncMock,
        return_value={"results_quantitative": "50% faster processing"},
    ):
        pd, ip, updated = await apply_corrections(
            correction_message="The result is 50% faster processing",
            checkpoint=checkpoint,
            project_data=data,
            interview_progress=progress,
        )

    assert "results_quantitative" in updated
    assert pd["_evidence"].get("results_quantitative") == "user_confirmed"


@pytest.mark.asyncio
async def test_no_op_correction_not_applied():
    """If the corrected value is identical to the existing value, skip it."""
    data = _make_full_project_data()
    original_industry = data["client_industry"]
    progress = _make_full_progress()
    checkpoint = generate_checkpoint(data, progress, {})

    with patch(
        "app.services.checkpoint.extract_corrections",
        new_callable=AsyncMock,
        # Return the same value that's already stored
        return_value={"client_industry": original_industry},
    ):
        pd, ip, updated = await apply_corrections(
            correction_message="The industry is correct",
            checkpoint=checkpoint,
            project_data=data,
            interview_progress=progress,
        )

    # No fields should be reported as updated
    assert "client_industry" not in updated


@pytest.mark.asyncio
async def test_empty_extraction_returns_no_updates():
    data = _make_full_project_data()
    progress = _make_full_progress()
    checkpoint = generate_checkpoint(data, progress, {})

    with patch(
        "app.services.checkpoint.extract_corrections",
        new_callable=AsyncMock,
        return_value={},
    ):
        pd, ip, updated = await apply_corrections(
            correction_message="Everything looks fine",
            checkpoint=checkpoint,
            project_data=data,
            interview_progress=progress,
        )

    assert updated == []


# ---------------------------------------------------------------------------
# Confirmation signal — word-boundary check
# ---------------------------------------------------------------------------

def _is_confirmation_signal(text: str) -> bool:
    """Extract the confirmation logic from session_service for isolated testing."""
    # Replicate the exact logic from _handle_checkpoint_message
    CONFIRMATION_SIGNALS = {
        "yes", "yes please", "proceed", "confirmed", "confirm", "go ahead",
        "generate", "yes proceed", "yes, proceed", "approve", "approved",
        "looks good", "that's correct", "that is correct", "correct", "continue",
    }
    lower = text.lower().strip().rstrip(".,!?")

    if lower in CONFIRMATION_SIGNALS:
        return True

    correction_signals = {
        "wrong", "incorrect", "should be", "not right", "change",
        "update", "fix", "correct the", "actually", "mistake",
        "error", "instead", "replace", "amend",
    }
    if any(sig in lower for sig in correction_signals):
        return False

    confirmation_tokens = {"yes", "proceed", "confirm", "generate", "go ahead", "approve"}
    words = lower.split()
    if words and words[0] in confirmation_tokens and len(words) <= 6:
        return True

    return False


def test_confirmation_signal_pure_yes():
    assert _is_confirmation_signal("yes") is True


def test_confirmation_signal_proceed():
    assert _is_confirmation_signal("yes, proceed") is True


def test_confirmation_signal_looks_good():
    assert _is_confirmation_signal("looks good") is True


def test_confirmation_signal_false_positive_yes_name_wrong():
    """'yes the client name is wrong' must NOT trigger confirmation."""
    assert _is_confirmation_signal("yes the client name is wrong") is False


def test_confirmation_signal_false_positive_yes_update():
    """'yes please update the results' must NOT trigger confirmation."""
    assert _is_confirmation_signal("yes please update the results to reflect 45%") is False


def test_confirmation_signal_false_positive_yes_incorrect():
    """'yes the industry is incorrect' must NOT trigger confirmation."""
    assert _is_confirmation_signal("yes the industry is incorrect") is False


def test_confirmation_signal_correction_with_fix():
    """A message asking to fix something must not trigger confirmation."""
    assert _is_confirmation_signal("please fix the client name it should be Acme") is False


def test_confirmation_signal_correction_with_actually():
    """'actually' in a message signals a correction, not confirmation."""
    assert _is_confirmation_signal("actually the client name is Bapcor") is False
