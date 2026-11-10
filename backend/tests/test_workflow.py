"""Tests for the workflow state machine."""

import pytest
from app.services.workflow import WorkflowState, WorkflowError, transition, can_generate, can_checkpoint


def test_valid_transition_interviewing_to_checkpoint():
    result = transition("interviewing", "checkpoint_ready")
    assert result == WorkflowState.CHECKPOINT_READY


def test_valid_transition_checkpoint_to_awaiting():
    result = transition("checkpoint_ready", "awaiting_confirmation")
    assert result == WorkflowState.AWAITING_CONFIRMATION


def test_valid_transition_awaiting_to_generating():
    result = transition("awaiting_confirmation", "generating")
    assert result == WorkflowState.GENERATING


def test_valid_transition_generating_to_draft_ready():
    result = transition("generating", "draft_ready")
    assert result == WorkflowState.DRAFT_READY


def test_valid_transition_draft_to_revision():
    result = transition("draft_ready", "revision")
    assert result == WorkflowState.REVISION


def test_valid_transition_draft_to_finalised():
    result = transition("draft_ready", "finalised")
    assert result == WorkflowState.FINALISED


def test_invalid_transition_interviewing_to_generating():
    with pytest.raises(WorkflowError):
        transition("interviewing", "generating")


def test_invalid_transition_generating_to_interviewing():
    with pytest.raises(WorkflowError):
        transition("generating", "interviewing")


def test_invalid_transition_unknown_state():
    with pytest.raises(WorkflowError):
        transition("unknown_state", "interviewing")


def test_can_generate_awaiting():
    assert can_generate("awaiting_confirmation") is True


def test_can_generate_interviewing():
    assert can_generate("interviewing") is False


def test_can_checkpoint_checkpoint_ready():
    assert can_checkpoint("checkpoint_ready") is True


def test_can_checkpoint_interviewing():
    assert can_checkpoint("interviewing") is False
