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
