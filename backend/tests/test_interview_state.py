"""Tests for interview state management."""

import pytest
from app.services.interview_state import (
    InterviewStateManager,
    TopicState,
    default_interview_progress,
    default_project_data,
    INTERVIEW_TOPICS,
    OPTIONAL_TOPICS,
)


def test_default_project_data_has_all_topics():
    data = default_project_data()
    for topic in INTERVIEW_TOPICS:
        assert topic in data


def test_default_interview_progress():
    progress = default_interview_progress()
    assert "topic_states" in progress
    for topic in INTERVIEW_TOPICS:
        assert progress["topic_states"][topic] == TopicState.NOT_STARTED


def test_mark_topic_completed():
    progress = default_interview_progress()
    InterviewStateManager.mark_topic(progress, "project_name", TopicState.COMPLETED)
    assert progress["topic_states"]["project_name"] == TopicState.COMPLETED.value
    assert "project_name" in progress["completed_dimensions"]


def test_mark_topic_declined():
    progress = default_interview_progress()
    InterviewStateManager.mark_topic(progress, "discovery_advice", TopicState.DECLINED)
    assert progress["topic_states"]["discovery_advice"] == TopicState.DECLINED.value
    # Declined should still be in completed_dimensions so it isn't re-asked
    assert "discovery_advice" in progress["completed_dimensions"]


def test_is_topic_done_completed():
    progress = default_interview_progress()
    InterviewStateManager.mark_topic(progress, "project_name", TopicState.COMPLETED)
    assert InterviewStateManager.is_topic_done(progress, "project_name") is True


def test_is_topic_done_declined():
    progress = default_interview_progress()
    InterviewStateManager.mark_topic(progress, "client_feedback", TopicState.DECLINED)
    assert InterviewStateManager.is_topic_done(progress, "client_feedback") is True


def test_is_topic_done_not_started():
    progress = default_interview_progress()
    assert InterviewStateManager.is_topic_done(progress, "project_name") is False


def test_set_field_stores_evidence():
    data = default_project_data()
    InterviewStateManager.set_field(data, "client_name", "ACME Pty Ltd", evidence_level="verified")
    assert data["client_name"] == "ACME Pty Ltd"
    assert data["_evidence"]["client_name"] == "verified"


def test_apply_updates_returns_updated_fields():
    data = default_project_data()
    progress = default_interview_progress()
    updates = {
        "project_name": "Project Alpha",
        "client_industry": "Logistics",
    }
    updated = InterviewStateManager.apply_updates(data, progress, updates)
    assert "project_name" in updated
    assert "client_industry" in updated
    assert data["project_name"] == "Project Alpha"


def test_apply_updates_skips_private_fields():
    data = default_project_data()
    progress = default_interview_progress()
    updates = {"_evidence": {"hacked": True}}
    updated = InterviewStateManager.apply_updates(data, progress, updates)
    assert updated == []


def test_apply_updates_skips_unknown_fields():
    data = default_project_data()
    progress = default_interview_progress()
    updates = {"unknown_field": "some value"}
    updated = InterviewStateManager.apply_updates(data, progress, updates)
    assert updated == []


def test_required_topics_complete_false_when_missing():
    data = default_project_data()
    progress = default_interview_progress()
    assert InterviewStateManager.required_topics_complete(data, progress) is False


def test_required_topics_complete_true_when_all_set():
    data = default_project_data()
    progress = default_interview_progress()
    mandatory = [t for t in INTERVIEW_TOPICS if t not in OPTIONAL_TOPICS]
    for topic in mandatory:
        InterviewStateManager.set_field(data, topic, f"value for {topic}")
        InterviewStateManager.mark_topic(progress, topic, TopicState.COMPLETED)
    assert InterviewStateManager.required_topics_complete(data, progress) is True


def test_next_topic_returns_first_unasked():
    data = default_project_data()
    progress = default_interview_progress()
    next_t = InterviewStateManager.next_topic(data, progress)
    assert next_t == INTERVIEW_TOPICS[0]


def test_next_topic_skips_completed():
    data = default_project_data()
    progress = default_interview_progress()
    InterviewStateManager.set_field(data, "project_name", "Test Project")
    InterviewStateManager.mark_topic(progress, "project_name", TopicState.COMPLETED)
    next_t = InterviewStateManager.next_topic(data, progress)
    assert next_t == INTERVIEW_TOPICS[1]


def test_next_topic_skips_optionals_before_mandatory_done():
    """Optional topics should not be served until mandatory ones are complete."""
    data = default_project_data()
    progress = default_interview_progress()
    # Mark discovery_advice (optional) as asked — it should still be skipped
    InterviewStateManager.mark_topic(progress, "discovery_advice", TopicState.ASKED)
    # Mandatory topics are not done yet
    next_t = InterviewStateManager.next_topic(data, progress)
    # Should NOT return an optional topic
    assert next_t not in OPTIONAL_TOPICS or next_t is None


def test_declined_does_not_re_ask():
    """A declined topic should never be returned as next topic."""
    data = default_project_data()
    progress = default_interview_progress()
    InterviewStateManager.mark_topic(progress, "discovery_advice", TopicState.DECLINED)
    # Complete all mandatory topics
    mandatory = [t for t in INTERVIEW_TOPICS if t not in OPTIONAL_TOPICS]
    for topic in mandatory:
        InterviewStateManager.set_field(data, topic, f"value")
        InterviewStateManager.mark_topic(progress, topic, TopicState.COMPLETED)
    # Next optional shouldn't be discovery_advice since it's declined
    next_t = InterviewStateManager.next_topic(data, progress)
    assert next_t != "discovery_advice"


def test_evidence_summary():
    data = default_project_data()
    InterviewStateManager.set_field(data, "project_name", "Test", evidence_level="verified")
    InterviewStateManager.set_field(data, "client_name", "Acme", evidence_level="unverified")
    summary = InterviewStateManager.evidence_summary(data)
    assert summary["project_name"] == "verified"
    assert summary["client_name"] == "unverified"


@pytest.mark.asyncio
async def test_interview_engine_blocks_phase_leak_in_question():
    """Verify _generate_question intercepts Phase 2/3 draft leaks and returns a single question."""
    from unittest.mock import AsyncMock, patch
    from app.services.interview_engine import InterviewEngine

    engine = InterviewEngine()
    data = default_project_data()
    leaked_draft = (
        "# Custom Logistics Software | Jaarvis Case Study\n\n"
        "## Executive Summary\n\nFake draft leaked in interview."
    )
    with patch(
        "app.services.interview_engine.chat_completion",
        new_callable=AsyncMock,
        return_value=leaked_draft,
    ):
        reply = await engine._generate_question(
            next_topic="results_qualitative",
            updated_fields=["results_quantitative"],
            user_message="40% efficiency gain",
            project_data=data,
            conversation_history=[],
        )

    assert not reply.startswith("# ")
    assert "## Executive Summary" not in reply
    assert "qualitative" in reply.lower()


@pytest.mark.asyncio
async def test_interview_stays_interviewing_while_optional_topics_remain():
    """Verify workflow_state does not flip to checkpoint_ready while still asking optional topics."""
    from unittest.mock import AsyncMock, patch
    from app.services.interview_engine import InterviewEngine

    engine = InterviewEngine()
    data = default_project_data()
    progress = default_interview_progress()
    mandatory = [t for t in INTERVIEW_TOPICS if t not in OPTIONAL_TOPICS]
    for topic in mandatory:
        if topic != "results_qualitative":
            InterviewStateManager.set_field(data, topic, f"val for {topic}")
            InterviewStateManager.mark_topic(progress, topic, TopicState.COMPLETED)

    InterviewStateManager.mark_topic(progress, "results_qualitative", TopicState.ASKED)

    with (
        patch(
            "app.services.interview_engine.extract_information",
            new_callable=AsyncMock,
            return_value={"results_qualitative": "Faster dispatch across teams"},
        ),
        patch(
            "app.services.interview_engine.chat_completion",
            new_callable=AsyncMock,
            return_value="Did Jaarvis provide any upfront discovery advice?",
        ),
    ):
        out = await engine.process_message(
            user_message="Faster dispatch across teams",
            project_data=data,
            interview_progress=progress,
            conversation_history=[],
            last_question="Could you share qualitative improvements?",
            last_topic="results_qualitative",
            workflow_state="interviewing",
        )

    assert out["last_topic"] == "discovery_advice"
    assert out["new_workflow_state"] == "interviewing"


@pytest.mark.asyncio
async def test_interview_does_not_deadlock_on_results_qualitative_when_quantitative_present():
    """Reproduce session 1714f653 scenario: results_qualitative was asked while quantitative is set,
    then user answers 'yes' to a proceed prompt or skips — should advance cleanly to checkpoint_ready."""
    from unittest.mock import AsyncMock, patch
    from app.services.interview_engine import InterviewEngine

    engine = InterviewEngine()
    data = default_project_data()
    progress = default_interview_progress()
    for topic in INTERVIEW_TOPICS:
        if topic == "results_qualitative":
            InterviewStateManager.mark_topic(progress, topic, TopicState.ASKED)
        elif topic in OPTIONAL_TOPICS:
            InterviewStateManager.mark_topic(progress, topic, TopicState.DECLINED)
        else:
            InterviewStateManager.set_field(data, topic, f"val for {topic}")
            InterviewStateManager.mark_topic(progress, topic, TopicState.COMPLETED)

    with (
        patch(
            "app.services.interview_engine.extract_information",
            new_callable=AsyncMock,
            return_value={},
        ),
        patch(
            "app.services.interview_engine.chat_completion",
            new_callable=AsyncMock,
            return_value="Shall I prepare the evidence checkpoint for your review?",
        ),
    ):
        out = await engine.process_message(
            user_message="yes",
            project_data=data,
            interview_progress=progress,
            conversation_history=[],
            last_question="Would you like me to proceed with generating the full draft?",
            last_topic="results_qualitative",
            workflow_state="interviewing",
        )

    assert out["new_workflow_state"] == "checkpoint_ready"
    assert out["last_topic"] is None


@pytest.mark.asyncio
async def test_checkpoint_transition_and_chat_completion_end_with_user_turn():
    """Verify _generate_checkpoint_transition_message and _ensure_trailing_user_turn always end with a 'user' message."""
    from unittest.mock import AsyncMock, patch
    from app.services.interview_engine import InterviewEngine
    from app.services.llm_client import _ensure_trailing_user_turn

    engine = InterviewEngine()
    history_ending_with_assistant = [
        {"role": "user", "content": "Answer"},
        {"role": "assistant", "content": "Previous question?"},
    ]

    with patch(
        "app.services.interview_engine.chat_completion",
        new_callable=AsyncMock,
        return_value="Shall I prepare the evidence checkpoint for your review?",
    ) as mock_cc:
        await engine._generate_checkpoint_transition_message(
            project_data={},
            conversation_history=history_ending_with_assistant,
            user_message="No other materials.",
        )
        sent_msgs = mock_cc.call_args.kwargs["messages"]
        assert sent_msgs[-1]["role"] == "user"
        assert sent_msgs[-1]["content"] == "No other materials."

    # Verify _ensure_trailing_user_turn handles both empty and assistant-ending lists
    assert _ensure_trailing_user_turn([])[-1]["role"] == "user"
    assert _ensure_trailing_user_turn(history_ending_with_assistant)[-1]["role"] == "user"
    already_valid = [{"role": "user", "content": "Hello"}]
    assert _ensure_trailing_user_turn(already_valid) == already_valid


def test_supporting_materials_asks_for_additional_draft_content_not_uploads():
    """Verify supporting_materials prompts for unasked additional draft content rather than diagrams/uploads."""
    from app.services.interview_engine import TOPIC_INTENTS, _FALLBACK_QUESTIONS

    intent = TOPIC_INTENTS["supporting_materials"].lower()
    fallback = _FALLBACK_QUESTIONS["supporting_materials"].lower()
    assert "do not ask for screenshots, diagrams, or document uploads" in intent
    assert "additional" in intent
    assert "additional content" in fallback
    assert "upload" not in fallback
    assert "diagrams" not in fallback


@pytest.mark.asyncio
async def test_optional_topic_declarative_decline_advances_instead_of_looping():
    """Conversational negative reply on an asked optional topic marks it declined and advances."""
    from unittest.mock import AsyncMock, patch
    from app.services.interview_engine import InterviewEngine

    engine = InterviewEngine()
    data = default_project_data()
    progress = default_interview_progress()
    mandatory = [t for t in INTERVIEW_TOPICS if t not in OPTIONAL_TOPICS]
    for topic in mandatory:
        InterviewStateManager.set_field(data, topic, f"val for {topic}")
        InterviewStateManager.mark_topic(progress, topic, TopicState.COMPLETED)

    InterviewStateManager.mark_topic(progress, "discovery_advice", TopicState.ASKED)

    with (
        patch(
            "app.services.interview_engine.extract_information",
            new_callable=AsyncMock,
            return_value={},
        ),
        patch(
            "app.services.interview_engine.chat_completion",
            new_callable=AsyncMock,
            return_value="Were any alternative platforms considered?",
        ),
    ):
        out = await engine.process_message(
            user_message="Focused purely on the delivery of the agreed solution.",
            project_data=data,
            interview_progress=progress,
            conversation_history=[],
            last_question="Did Jaarvis provide upfront discovery advice or focus purely on delivery?",
            last_topic="discovery_advice",
            workflow_state="interviewing",
        )

    assert progress["topic_states"]["discovery_advice"] == TopicState.DECLINED.value
    assert out["last_topic"] == "alternatives_considered"


@pytest.mark.asyncio
async def test_interview_blocks_markdown_checkpoint_leak_structurally():
    """Any Markdown-headed Evidence Checkpoint leaked during Phase 1 is caught and replaced."""
    from unittest.mock import AsyncMock, patch
    from app.services.interview_engine import InterviewEngine

    engine = InterviewEngine()
    data = default_project_data()
    leaked_checkpoint = (
        "Understood.\n\n### Evidence Checkpoint & Confirmation\n\n"
        "#### 1. Project Overview\n* Project: Trial"
    )
    with patch(
        "app.services.interview_engine.chat_completion",
        new_callable=AsyncMock,
        return_value=leaked_checkpoint,
    ):
        reply = await engine._generate_question(
            next_topic="alternatives_considered",
            updated_fields=[],
            user_message="Focused purely on delivery.",
            project_data=data,
            conversation_history=[],
        )

    assert "Evidence Checkpoint" not in reply
    assert "###" not in reply
    assert "alternative" in reply.lower()


@pytest.mark.asyncio
async def test_semantic_proceed_to_checkpoint_readies_checkpoint_without_keyword_list():
    """Semantic _proceed_to_checkpoint transitions to checkpoint_ready and sets ready_to_generate=True."""
    from unittest.mock import AsyncMock, patch
    from app.services.checkpoint import generate_checkpoint
    from app.services.interview_engine import InterviewEngine

    engine = InterviewEngine()
    data = default_project_data()
    progress = default_interview_progress()
    InterviewStateManager.set_field(data, "business_challenge", "Manual ticket triage.")
    InterviewStateManager.set_field(data, "solution_description", "Automated triage portal.")
    InterviewStateManager.mark_topic(progress, "business_challenge", TopicState.COMPLETED)
    InterviewStateManager.mark_topic(progress, "solution_description", TopicState.COMPLETED)
    InterviewStateManager.mark_topic(progress, "existing_processes", TopicState.ASKED)

    with (
        patch(
            "app.services.interview_engine.extract_information",
            new_callable=AsyncMock,
            return_value={"_proceed_to_checkpoint": True},
        ),
        patch(
            "app.services.interview_engine.chat_completion",
            new_callable=AsyncMock,
            return_value="Shall I prepare the evidence checkpoint for your review?",
        ),
    ):
        out = await engine.process_message(
            user_message="proceed with what u have",
            project_data=data,
            interview_progress=progress,
            conversation_history=[],
            last_question="Would you like to target a keyword, or shall we proceed with what we have?",
            last_topic="existing_processes",
            workflow_state="interviewing",
        )

    assert out["new_workflow_state"] == "checkpoint_ready"
    assert "_proceed_to_checkpoint" not in out["project_data"]
    cp = generate_checkpoint(out["project_data"], out["interview_progress"], {})
    assert cp["ready_to_generate"] is True


def test_seo_keywords_prompt_requests_tailored_examples():
    """Verify seo_keywords topic intent and fallback instruct proposing concrete examples."""
    from app.services.interview_engine import TOPIC_INTENTS, _FALLBACK_QUESTIONS

    intent = TOPIC_INTENTS["seo_keywords"].lower()
    fallback = _FALLBACK_QUESTIONS["seo_keywords"].lower()
    assert "suggest 2" in intent and "example" in intent
    assert "e.g." in fallback or "custom software development" in fallback
