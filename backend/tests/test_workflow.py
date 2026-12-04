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


@pytest.mark.asyncio
async def test_unified_revision_updates_project_data_checkpoint_and_draft(client, db_session):
    """Submitting a revision syncs new project facts into project_data, checkpoint, draft_history, and draft."""
    from unittest.mock import AsyncMock, patch
    from app.models.session import CaseStudySession
    from app.services.interview_state import default_interview_progress, default_project_data

    pd = default_project_data()
    pd["project_name"] = "Logistics Portal"
    pd["client_name"] = "Australian Logistics Firm"
    pd["results_qualitative"] = "Improved coordination"
    session = CaseStudySession(
        title="Unified Revision Test",
        workflow_state="draft_ready",
        project_data=pd,
        interview_progress=default_interview_progress(),
        checkpoint={
            "verified": {"client_name": {"value": "Australian Logistics Firm", "source": "user"}},
            "unverified": {},
            "missing": {},
            "declined": {},
            "seo": {},
            "permissions": {"public_ready": False},
            "clarifications_needed": [],
            "ready_to_generate": True,
        },
        checkpoint_confirmed=True,
        draft={
            "content": "# Logistics Portal\n\n## Executive Summary\n\nOriginal draft text.",
            "sections": {},
            "seo_metadata": {"primary_keyword": "logistics portal"},
            "image_briefs": [],
            "validation": {"valid": True, "warnings": [], "errors": [], "unconfirmed_claims": [], "seo_issues": []},
            "word_count": 8,
        },
    )
    db_session.add(session)
    await db_session.commit()
    await db_session.refresh(session)

    revised_md = "# Logistics Portal\n\n## Executive Summary\n\nUpdated with Python and FastAPI."
    with (
        patch(
            "app.services.checkpoint.extract_corrections",
            new_callable=AsyncMock,
            return_value={"tech_stack": "Python, FastAPI"},
        ),
        patch(
            "app.services.generation.chat_completion",
            new_callable=AsyncMock,
            return_value=revised_md,
        ),
    ):
        res = await client.post(
            f"/api/v1/sessions/{session.id}/draft/revise",
            json={"instructions": "Add tech stack Python and FastAPI"},
        )

    assert res.status_code == 200
    body = res.json()
    assert body["checkpoint_updated"] is True
    assert "tech_stack" in body["updated_fields"]
    assert "Python and FastAPI" in body["draft"]["content"]

    sess_res = await client.get(f"/api/v1/sessions/{session.id}")
    sess_data = sess_res.json()
    assert sess_data["project_data"]["tech_stack"] == "Python, FastAPI"
    assert sess_data["checkpoint"]["verified"]["tech_stack"]["value"] == "Python, FastAPI"
    assert sess_data["checkpoint_confirmed"] is True
    assert len(sess_data["draft_history"]) == 1

    # Also test short chat revision trigger ('Shorten Executive Summary')
    with (
        patch(
            "app.services.checkpoint.extract_corrections",
            new_callable=AsyncMock,
            return_value={},
        ),
        patch(
            "app.services.generation.chat_completion",
            new_callable=AsyncMock,
            return_value="# Logistics Portal\n\n## Executive Summary\n\nConcise summary.",
        ),
    ):
        chat_res = await client.post(
            f"/api/v1/sessions/{session.id}/messages/",
            json={"message": "Shorten Executive Summary"},
        )
    assert chat_res.status_code == 200
    assert chat_res.json()["draft_updated"] is True


@pytest.mark.asyncio
async def test_upload_custom_template_and_regenerate_draft(client, db_session):
    """Uploading a custom template after generation lets /generate?force=true archive history and regenerate."""
    from unittest.mock import AsyncMock, patch
    from app.models.session import CaseStudySession
    from app.services.interview_state import default_interview_progress, default_project_data

    pd = default_project_data()
    pd["project_name"] = "Fleet Telemetry"
    pd["client_name"] = "Pacific Transport"
    session = CaseStudySession(
        title="Template Regenerate Test",
        workflow_state="draft_ready",
        project_data=pd,
        interview_progress=default_interview_progress(),
        checkpoint={"verified": {}, "unverified": {}, "missing": {}, "declined": {}, "seo": {}, "permissions": {}, "clarifications_needed": [], "ready_to_generate": True},
        checkpoint_confirmed=True,
        traditional_seo_assessment={"overall_score": 82},
        draft={
            "content": "# Fleet Telemetry\n\nOriginal default draft.",
            "sections": {},
            "seo_metadata": {"primary_keyword": "fleet telemetry"},
            "image_briefs": [],
            "validation": {"valid": True, "warnings": [], "errors": [], "unconfirmed_claims": [], "seo_issues": []},
            "word_count": 5,
        },
    )
    db_session.add(session)
    await db_session.commit()
    await db_session.refresh(session)

    # 1. Default POST /generate without force still short-circuits
    no_force_res = await client.post(f"/api/v1/sessions/{session.id}/generate")
    assert no_force_res.status_code == 200
    assert no_force_res.json()["message"] == "Draft already exists."
    assert no_force_res.json()["draft"]["content"] == "# Fleet Telemetry\n\nOriginal default draft."

    # 2. Upload a custom template after draft already exists
    custom_tpl = "# Custom Client Blueprint\n\n## Snapshot\n\n## Architecture\n\n## Outcomes"
    tpl_res = await client.post(
        f"/api/v1/sessions/{session.id}/template",
        json={"template": custom_tpl},
    )
    assert tpl_res.status_code == 200
    assert tpl_res.json()["custom_template"] == custom_tpl

    # 3. Failed regeneration rolls back cleanly without corrupting draft or history
    with patch(
        "app.services.session_service.generate_case_study",
        new_callable=AsyncMock,
        side_effect=RuntimeError("LLM temporary error"),
    ):
        err_res = await client.post(f"/api/v1/sessions/{session.id}/generate?force=true")
    assert err_res.status_code == 500
    sess_after_err = (await client.get(f"/api/v1/sessions/{session.id}")).json()
    assert sess_after_err["workflow_state"] == "draft_ready"
    assert sess_after_err["draft"]["content"] == "# Fleet Telemetry\n\nOriginal default draft."
    assert not sess_after_err.get("draft_history")

    # 4. Forced regeneration succeeds, uses custom_template, archives prior draft, clears stale SEO score
    regenerated_draft = {
        "content": "# Fleet Telemetry\n\n## Snapshot\n\nRegenerated with custom template.",
        "sections": {"Snapshot": "Regenerated with custom template."},
        "seo_metadata": {"primary_keyword": "fleet telemetry"},
        "image_briefs": [],
        "validation": {"valid": True, "warnings": [], "errors": [], "unconfirmed_claims": [], "seo_issues": []},
        "word_count": 9,
    }
    with patch(
        "app.services.session_service.generate_case_study",
        new_callable=AsyncMock,
        return_value=regenerated_draft,
    ) as mock_gen:
        regen_res = await client.post(f"/api/v1/sessions/{session.id}/generate?force=true")

    assert regen_res.status_code == 200
    assert mock_gen.await_count == 1
    assert mock_gen.call_args.kwargs["custom_template"] == custom_tpl
    assert regen_res.json()["draft"]["content"] == regenerated_draft["content"]
    assert regen_res.json()["workflow_state"] == "draft_ready"

    sess_after_ok = (await client.get(f"/api/v1/sessions/{session.id}")).json()
    assert sess_after_ok["traditional_seo_assessment"] is None
    assert len(sess_after_ok["draft_history"]) == 1
    assert sess_after_ok["draft_history"][0]["action"] == "regenerated"
    assert sess_after_ok["draft_history"][0]["custom_template_used"] is True
    assert sess_after_ok["draft_history"][0]["draft"]["content"] == "# Fleet Telemetry\n\nOriginal default draft."

    # 5. Regenerating a finalised session is rejected cleanly
    session.workflow_state = "finalised"
    await db_session.commit()
    fin_res = await client.post(f"/api/v1/sessions/{session.id}/generate?force=true")
    assert fin_res.status_code == 400


@pytest.mark.asyncio
async def test_sqlite_wal_and_busy_timeout_configured(_engine):
    """Configured SQLite engine enables WAL journal mode and busy_timeout."""
    from sqlalchemy import text

    async with _engine.connect() as conn:
        mode = (await conn.execute(text("PRAGMA journal_mode"))).scalar()
        timeout = (await conn.execute(text("PRAGMA busy_timeout"))).scalar()

    assert str(mode).lower() == "wal"
    assert int(timeout) == 15000


@pytest.mark.asyncio
async def test_concurrent_multi_user_sessions_succeed_without_lock_errors(client):
    """Multiple concurrent users creating and messaging distinct sessions never hit SQLite lock errors."""
    import asyncio
    from unittest.mock import AsyncMock, patch

    async def fake_process_message(self, *, user_message, project_data, interview_progress, **_kwargs):
        await asyncio.sleep(0.02)
        return {
            "project_data": project_data,
            "interview_progress": interview_progress,
            "last_question": "Next question?",
            "last_topic": "project_overview",
            "new_workflow_state": "interviewing",
            "reply": f"Ack: {user_message}",
        }

    with (
        patch(
            "app.services.interview_engine.InterviewEngine.generate_greeting",
            new_callable=AsyncMock,
            return_value="Welcome! What is the project name?",
        ),
        patch(
            "app.services.interview_engine.InterviewEngine.process_message",
            new=fake_process_message,
        ),
    ):
        created = await asyncio.gather(
            *[client.post("/api/v1/sessions/", json={"title": f"User {i}"}) for i in range(8)]
        )
        assert all(r.status_code == 201 for r in created)
        session_ids = [r.json()["session"]["id"] for r in created]

        msg_responses = await asyncio.gather(
            *[
                client.post(
                    f"/api/v1/sessions/{sid}/messages/",
                    json={"message": f"Update from user {idx}"},
                )
                for idx, sid in enumerate(session_ids)
            ]
        )

    assert all(r.status_code == 200 for r in msg_responses)
    for idx, sid in enumerate(session_ids):
        sess = (await client.get(f"/api/v1/sessions/{sid}")).json()
        user_msgs = [m["content"] for m in sess["conversation_history"] if m["role"] == "user"]
        assert user_msgs == [f"Update from user {idx}"]


@pytest.mark.asyncio
async def test_concurrent_same_session_requests_do_not_lose_updates(client):
    """Overlapping requests to the same session_id are serialized so neither update is lost."""
    import asyncio
    from unittest.mock import AsyncMock, patch

    async def fake_process_message(self, *, user_message, project_data, interview_progress, **_kwargs):
        await asyncio.sleep(0.05)
        return {
            "project_data": project_data,
            "interview_progress": interview_progress,
            "last_question": "Follow-up?",
            "last_topic": "client_background",
            "new_workflow_state": "interviewing",
            "reply": f"Reply to: {user_message}",
        }

    with (
        patch(
            "app.services.interview_engine.InterviewEngine.generate_greeting",
            new_callable=AsyncMock,
            return_value="Welcome! What is the project name?",
        ),
        patch(
            "app.services.interview_engine.InterviewEngine.process_message",
            new=fake_process_message,
        ),
    ):
        create_res = await client.post("/api/v1/sessions/", json={"title": "Concurrent Same Session"})
        assert create_res.status_code == 201
        session_id = create_res.json()["session"]["id"]

        r1, r2 = await asyncio.gather(
            client.post(f"/api/v1/sessions/{session_id}/messages/", json={"message": "First detail"}),
            client.post(f"/api/v1/sessions/{session_id}/messages/", json={"message": "Second detail"}),
        )

    assert r1.status_code == 200
    assert r2.status_code == 200

    sess = (await client.get(f"/api/v1/sessions/{session_id}")).json()
    user_msgs = [m["content"] for m in sess["conversation_history"] if m["role"] == "user"]
    assistant_msgs = [m["content"] for m in sess["conversation_history"] if m["role"] == "assistant"]
    assert sorted(user_msgs) == ["First detail", "Second detail"]
    assert any("Reply to: First detail" == m for m in assistant_msgs)
    assert any("Reply to: Second detail" == m for m in assistant_msgs)
