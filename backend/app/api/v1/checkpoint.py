"""Checkpoint retrieval and correction API."""

from __future__ import annotations

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.messages import _run_generation
from app.core.database import get_db
from app.services.checkpoint import confirm_all_populated_fields, format_checkpoint_for_display
from app.services.session_service import SessionService
from app.services.workflow import WorkflowState

router = APIRouter(prefix="/sessions/{session_id}/checkpoint", tags=["checkpoint"])


class CorrectCheckpointRequest(BaseModel):
    correction: str


@router.get("/")
async def get_checkpoint(
    session_id: str,
    db: AsyncSession = Depends(get_db),
) -> dict:
    svc = SessionService(db)
    session = await svc.get_session(session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found.")

    checkpoint = await svc.get_checkpoint(session)
    if not checkpoint:
        raise HTTPException(status_code=404, detail="No checkpoint available yet.")

    return {
        "checkpoint": checkpoint,
        "formatted": format_checkpoint_for_display(checkpoint),
        "workflow_state": session.workflow_state,
        "checkpoint_confirmed": session.checkpoint_confirmed,
    }


@router.post("/confirm")
async def confirm_checkpoint(
    session_id: str,
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
) -> dict:
    """Explicitly confirm the checkpoint to trigger generation."""
    svc = SessionService(db)
    async with svc.locked_session(session_id) as session:
        if not session:
            raise HTTPException(status_code=404, detail="Session not found.")

        if not session.checkpoint:
            raise HTTPException(status_code=400, detail="No checkpoint to confirm.")

        if session.checkpoint_confirmed and session.workflow_state == WorkflowState.DRAFT_READY.value:
            return {
                "message": "Checkpoint already confirmed and draft is ready.",
                "workflow_state": session.workflow_state,
            }

        session.checkpoint_confirmed = True
        session.project_data = confirm_all_populated_fields(session.project_data)
        from sqlalchemy.orm.attributes import flag_modified
        flag_modified(session, "project_data")
        await svc._generate_and_attach_checkpoint(session)
        session.checkpoint_confirmed = True
        session.workflow_state = WorkflowState.GENERATING.value
        await db.commit()

        background_tasks.add_task(_run_generation, session_id)

        return {
            "message": "Checkpoint confirmed. Case study generation started.",
            "workflow_state": session.workflow_state,
        }


@router.post("/correct")
async def correct_checkpoint(
    session_id: str,
    request: CorrectCheckpointRequest,
    db: AsyncSession = Depends(get_db),
) -> dict:
    """Apply corrections to the checkpoint."""
    from app.services.checkpoint import apply_corrections

    svc = SessionService(db)
    async with svc.locked_session(session_id) as session:
        if not session:
            raise HTTPException(status_code=404, detail="Session not found.")

        if not session.checkpoint:
            raise HTTPException(status_code=400, detail="No checkpoint to correct.")

        pd, ip, updated_fields = await apply_corrections(
            correction_message=request.correction,
            checkpoint=session.checkpoint,
            project_data=session.project_data,
            interview_progress=session.interview_progress,
            seo_config=session.seo_config,
        )
        session.project_data = pd
        session.interview_progress = ip
        session.checkpoint_confirmed = False  # Reset confirmation after correction

        from sqlalchemy.orm.attributes import flag_modified
        flag_modified(session, "project_data")
        flag_modified(session, "interview_progress")
        if session.seo_config:
            flag_modified(session, "seo_config")

        # Regenerate checkpoint from updated structured state
        await svc._generate_and_attach_checkpoint(session)
        await db.commit()

        return {
            "updated_fields": updated_fields,
            "checkpoint": session.checkpoint,
            "formatted": format_checkpoint_for_display(session.checkpoint),
        }
