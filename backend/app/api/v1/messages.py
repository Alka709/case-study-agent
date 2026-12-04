"""Message API — the main conversational endpoint."""

from __future__ import annotations

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.services.session_service import SessionService
from app.services.workflow import WorkflowState

router = APIRouter(prefix="/sessions/{session_id}/messages", tags=["messages"])


class SendMessageRequest(BaseModel):
    message: str


@router.post("/")
async def send_message(
    session_id: str,
    request: SendMessageRequest,
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
) -> dict:
    """Send a message and get the assistant's reply.

    If the checkpoint is confirmed, case study generation is triggered
    as a background task to avoid blocking the HTTP response.
    """
    if not request.message.strip():
        raise HTTPException(status_code=400, detail="Message cannot be empty.")

    svc = SessionService(db)
    async with svc.locked_session(session_id) as session:
        if not session:
            raise HTTPException(status_code=404, detail="Session not found.")

        result = await svc.handle_message(session, request.message.strip())

        # If the message triggered generation, run it in background
        if result.get("trigger_generation"):
            background_tasks.add_task(_run_generation, session_id)

        return {
            "reply": result["reply"],
            "workflow_state": session.workflow_state,
            "trigger_generation": result.get("trigger_generation", False),
            "draft_updated": result.get("draft_updated", False),
            "checkpoint_updated": result.get("checkpoint_updated", False),
        }


@router.get("/")
async def get_messages(
    session_id: str,
    db: AsyncSession = Depends(get_db),
) -> dict:
    svc = SessionService(db)
    session = await svc.get_session(session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found.")
    return {"messages": session.conversation_history or []}


async def _run_generation(session_id: str) -> None:
    """Background task to generate the case study after checkpoint confirmation."""
    from app.core.database import AsyncSessionLocal

    async with AsyncSessionLocal() as bg_db:
        svc = SessionService(bg_db)
        async with svc.locked_session(session_id) as session:
            if not session:
                return
            try:
                await svc.generate(session)
                # Append a system message so the user is notified on next poll
                await svc._append_message(
                    session,
                    "assistant",
                    (
                        "Your case study draft is ready. "
                        "You can review it in the Draft panel. "
                        "Let me know if you'd like any revisions."
                    ),
                )
                await bg_db.commit()
            except Exception as exc:
                import logging
                logging.getLogger(__name__).error("Generation failed: %s", exc)
                if not session.draft:
                    session.workflow_state = WorkflowState.AWAITING_CONFIRMATION.value
                await bg_db.commit()
