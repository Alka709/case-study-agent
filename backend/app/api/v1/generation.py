"""Case study generation and draft management API."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm.attributes import flag_modified

from app.core.database import get_db
from app.services.session_service import SessionService
from app.services.workflow import WorkflowState

router = APIRouter(prefix="/sessions/{session_id}", tags=["generation"])


class RevisionRequest(BaseModel):
    instructions: str


class UpdateDraftRequest(BaseModel):
    content: str


@router.post("/generate")
async def generate(
    session_id: str,
    db: AsyncSession = Depends(get_db),
) -> dict:
    """Trigger case study generation.

    Requires the checkpoint to have been confirmed first.
    """
    svc = SessionService(db)
    session = await svc.get_session(session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found.")

    if not session.checkpoint_confirmed:
        raise HTTPException(
            status_code=400,
            detail="Checkpoint must be confirmed before generating. POST /checkpoint/confirm first.",
        )

    if session.workflow_state == WorkflowState.DRAFT_READY.value and session.draft:
        return {
            "message": "Draft already exists.",
            "workflow_state": session.workflow_state,
            "draft": session.draft,
        }

    try:
        draft = await svc.generate(session)
        return {
            "message": "Case study generated successfully.",
            "workflow_state": session.workflow_state,
            "draft": draft,
        }
    except Exception as exc:
        raise HTTPException(
            status_code=500,
            detail=f"Generation failed: {str(exc)}",
        )


@router.get("/draft")
async def get_draft(
    session_id: str,
    db: AsyncSession = Depends(get_db),
) -> dict:
    svc = SessionService(db)
    session = await svc.get_session(session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found.")
    if not session.draft:
        raise HTTPException(status_code=404, detail="No draft available yet.")
    return {
        "draft": session.draft,
        "workflow_state": session.workflow_state,
    }


@router.post("/draft/revise")
async def revise_draft(
    session_id: str,
    request: RevisionRequest,
    db: AsyncSession = Depends(get_db),
) -> dict:
    svc = SessionService(db)
    session = await svc.get_session(session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found.")
    if not session.draft:
        raise HTTPException(status_code=400, detail="No draft to revise.")

    from app.services.generation import revise_case_study

    revised = await revise_case_study(
        current_content=session.draft.get("content", ""),
        revision_instructions=request.instructions,
        project_data=session.project_data,
        seo_config=session.seo_config or {},
    )
    session.draft = revised
    session.traditional_seo_assessment = None
    session.workflow_state = WorkflowState.DRAFT_READY.value
    flag_modified(session, "draft")
    flag_modified(session, "traditional_seo_assessment")
    await db.commit()

    return {
        "message": "Draft revised.",
        "draft": revised,
        "workflow_state": session.workflow_state,
    }


@router.patch("/draft")
async def update_draft(
    session_id: str,
    request: UpdateDraftRequest,
    db: AsyncSession = Depends(get_db),
) -> dict:
    """Directly update draft content (manual edit)."""
    svc = SessionService(db)
    session = await svc.get_session(session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found.")

    draft = await svc.update_draft_content(session, request.content)
    return {"draft": draft}
