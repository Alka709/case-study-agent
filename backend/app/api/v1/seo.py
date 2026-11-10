"""SEO configuration and keyword API."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.services.session_service import SessionService
from app.services.seo.seo_service import generate_seo_metadata

router = APIRouter(prefix="/sessions/{session_id}/seo", tags=["seo"])


class UpdateSEORequest(BaseModel):
    primary_keyword: str | None = None
    secondary_keywords: list[str] | None = None
    keyword_source: str | None = None


@router.get("/")
async def get_seo_config(
    session_id: str,
    db: AsyncSession = Depends(get_db),
) -> dict:
    svc = SessionService(db)
    session = await svc.get_session(session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found.")

    seo_config = session.seo_config or {}
    metadata = generate_seo_metadata(session.project_data or {}, seo_config)
    return {
        "seo_config": seo_config,
        "generated_metadata": metadata,
    }


@router.patch("/")
async def update_seo_config(
    session_id: str,
    request: UpdateSEORequest,
    db: AsyncSession = Depends(get_db),
) -> dict:
    svc = SessionService(db)
    session = await svc.get_session(session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found.")

    updates = request.model_dump(exclude_none=True)
    if updates.get("primary_keyword") or updates.get("secondary_keywords"):
        updates["keyword_source"] = updates.get("keyword_source", "user_provided")

    config = await svc.update_seo_config(session, updates)
    return {"seo_config": config}


@router.get("/suggestions")
async def get_keyword_suggestions(
    session_id: str,
    db: AsyncSession = Depends(get_db),
) -> dict:
    svc = SessionService(db)
    session = await svc.get_session(session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found.")

    suggestions = await svc.get_keyword_suggestions(session)
    return {"suggestions": suggestions}


@router.get("/metadata")
async def get_seo_metadata(
    session_id: str,
    db: AsyncSession = Depends(get_db),
) -> dict:
    svc = SessionService(db)
    session = await svc.get_session(session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found.")

    metadata = generate_seo_metadata(session.project_data or {}, session.seo_config or {})
    return {"metadata": metadata}
