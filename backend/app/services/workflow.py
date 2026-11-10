"""Workflow state machine for case study generation.

States:
  interviewing        -> User is being interviewed. Default state.
  checkpoint_ready    -> Sufficient information collected; checkpoint generated.
  awaiting_confirmation -> Checkpoint shown; waiting for user to confirm or correct.
  generating          -> Case study is being generated.
  draft_ready         -> Draft has been generated and is available for review.
  revision            -> User has requested changes to the draft.
  finalised           -> User has accepted the final draft.

Transitions are validated so invalid state jumps fail loudly.
"""

from __future__ import annotations

from enum import Enum
from typing import Optional


class WorkflowState(str, Enum):
    INTERVIEWING = "interviewing"
    CHECKPOINT_READY = "checkpoint_ready"
    AWAITING_CONFIRMATION = "awaiting_confirmation"
    GENERATING = "generating"
    DRAFT_READY = "draft_ready"
    REVISION = "revision"
    FINALISED = "finalised"


# Valid transitions: from_state -> set of allowed to_states
_TRANSITIONS: dict[WorkflowState, set[WorkflowState]] = {
    WorkflowState.INTERVIEWING: {
        WorkflowState.CHECKPOINT_READY,
    },
    WorkflowState.CHECKPOINT_READY: {
        WorkflowState.AWAITING_CONFIRMATION,
        WorkflowState.INTERVIEWING,  # Allow going back
    },
    WorkflowState.AWAITING_CONFIRMATION: {
        WorkflowState.GENERATING,
        WorkflowState.INTERVIEWING,  # Corrections may require more interview
        WorkflowState.CHECKPOINT_READY,  # Regenerate checkpoint after correction
    },
    WorkflowState.GENERATING: {
        WorkflowState.DRAFT_READY,
        WorkflowState.AWAITING_CONFIRMATION,  # Generation failed, go back
    },
    WorkflowState.DRAFT_READY: {
        WorkflowState.REVISION,
        WorkflowState.FINALISED,
    },
    WorkflowState.REVISION: {
        WorkflowState.DRAFT_READY,
        WorkflowState.INTERVIEWING,  # Major rework
    },
    WorkflowState.FINALISED: {
        WorkflowState.REVISION,  # Unfinalise
    },
}


class WorkflowError(Exception):
    pass


def transition(current: str, target: str) -> WorkflowState:
    """Validate and return the new state.

    Raises WorkflowError if the transition is not permitted.
    """
    try:
        from_state = WorkflowState(current)
        to_state = WorkflowState(target)
    except ValueError as exc:
        raise WorkflowError(f"Unknown workflow state: {exc}") from exc

    allowed = _TRANSITIONS.get(from_state, set())
    if to_state not in allowed:
        raise WorkflowError(
            f"Invalid transition from '{from_state.value}' to '{to_state.value}'. "
            f"Allowed: {[s.value for s in allowed]}"
        )
    return to_state


def can_generate(state: str) -> bool:
    """Return True if case study generation is permitted in this state."""
    return state in {
        WorkflowState.AWAITING_CONFIRMATION.value,
        WorkflowState.GENERATING.value,
    }


def can_checkpoint(state: str) -> bool:
    """Return True if the checkpoint can be shown."""
    return state in {
        WorkflowState.CHECKPOINT_READY.value,
        WorkflowState.AWAITING_CONFIRMATION.value,
    }
