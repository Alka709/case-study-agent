"""Session management API endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.services.session_service import SessionService

router = APIRouter(prefix="/sessions", tags=["sessions"])


class CreateSessionRequest(BaseModel):
    title: str = "New Case Study"


class UpdateTitleRequest(BaseModel):
    title: str


@router.post("/", status_code=status.HTTP_201_CREATED)
async def create_session(
    request: CreateSessionRequest,
    db: AsyncSession = Depends(get_db),
) -> dict:
    svc = SessionService(db)
    session = await svc.create_session(request.title)
    greeting = await svc.get_greeting(session)
    return {
        "session": session.to_summary(),
        "greeting": greeting,
    }


@router.get("/")
async def list_sessions(db: AsyncSession = Depends(get_db)) -> dict:
    svc = SessionService(db)
    sessions = await svc.list_sessions()
    return {"sessions": [s.to_summary() for s in sessions]}


@router.get("/{session_id}")
async def get_session(session_id: str, db: AsyncSession = Depends(get_db)) -> dict:
    svc = SessionService(db)
    session = await svc.get_session(session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found.")
    return {
        "session": session.to_summary(),
        "workflow_state": session.workflow_state,
        "project_data": {
            k: v for k, v in session.project_data.items() if not k.startswith("_")
        } if session.project_data else {},
        "conversation_history": session.conversation_history or [],
        "checkpoint": session.checkpoint,
        "checkpoint_confirmed": session.checkpoint_confirmed,
        "draft": session.draft,
        "seo_assessment": session.seo_assessment,
        "traditional_seo_assessment": session.traditional_seo_assessment,
        "draft_history": session.draft_history or [],
        "seo_config": session.seo_config,
        "uploaded_documents": session.uploaded_documents,
        "interview_progress": session.interview_progress,
    }


@router.patch("/{session_id}/title")
async def update_title(
    session_id: str,
    request: UpdateTitleRequest,
    db: AsyncSession = Depends(get_db),
) -> dict:
    svc = SessionService(db)
    session = await svc.get_session(session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found.")
    await svc.update_session_title(session, request.title)
    return {"id": session_id, "title": request.title}


@router.delete("/{session_id}", status_code=status.HTTP_200_OK)
async def delete_session(
    session_id: str,
    db: AsyncSession = Depends(get_db),
) -> dict:
    svc = SessionService(db)
    deleted = await svc.delete_session(session_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Session not found.")
    return {"deleted": True}
