"""Session service — coordinates all components for a case study session.

This is the top-level orchestrator.  It handles:
  - Creating and loading sessions from the database
  - Routing messages to the interview engine or revision handler
  - Transitioning workflow states
  - Generating and updating checkpoints
  - Triggering case study generation
  - Document processing
"""

from __future__ import annotations

import asyncio
import logging
import weakref
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from typing import Any, AsyncIterator, Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm.attributes import flag_modified

from app.models.session import CaseStudySession
from app.services.checkpoint import (
    apply_corrections,
    confirm_all_populated_fields,
    format_checkpoint_for_display,
    generate_checkpoint,
)
from app.services.document_processor import (
    detect_seo_audit,
    extract_from_document,
    extract_seo_audit_issues,
    extract_text,
)
from app.services.generation import generate_case_study, revise_case_study
from app.services.interview_engine import InterviewEngine
from app.services.interview_state import (
    default_interview_progress,
    default_project_data,
)
from app.services.seo.seo_service import suggest_keywords
from app.services.workflow import WorkflowState, can_checkpoint, can_generate, transition

logger = logging.getLogger(__name__)

_session_locks: weakref.WeakValueDictionary[str, asyncio.Lock] = weakref.WeakValueDictionary()


@asynccontextmanager
async def session_lock(session_id: str) -> AsyncIterator[None]:
    """Serialize mutating operations for the same session_id within this process."""
    lock = _session_locks.get(session_id)
    if lock is None:
        lock = asyncio.Lock()
        _session_locks[session_id] = lock
    async with lock:
        yield

CONFIRMATION_SIGNALS = {
    "yes", "yes please", "proceed", "confirmed", "confirm", "go ahead",
    "generate", "yes proceed", "yes, proceed", "approve", "approved",
    "looks good", "that's correct", "that is correct", "correct", "continue",
}


class SessionService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db
        self.engine = InterviewEngine()

    # -----------------------------------------------------------------
    # Session CRUD
    # -----------------------------------------------------------------

    async def create_session(self, title: str = "New Case Study") -> CaseStudySession:
        session = CaseStudySession(
            title=title,
            workflow_state=WorkflowState.INTERVIEWING.value,
            project_data=default_project_data(),
            interview_progress=default_interview_progress(),
            conversation_history=[],
        )
        self.db.add(session)
        await self.db.commit()
        await self.db.refresh(session)
        return session

    async def get_session(self, session_id: str) -> Optional[CaseStudySession]:
        result = await self.db.execute(
            select(CaseStudySession).where(CaseStudySession.id == session_id)
        )
        return result.scalar_one_or_none()

    @asynccontextmanager
    async def locked_session(self, session_id: str) -> AsyncIterator[Optional[CaseStudySession]]:
        """Acquire the per-session lock and load a fresh session row from the DB."""
        async with session_lock(session_id):
            result = await self.db.execute(
                select(CaseStudySession)
                .where(CaseStudySession.id == session_id)
                .execution_options(populate_existing=True)
            )
            yield result.scalar_one_or_none()

    async def list_sessions(self) -> list[CaseStudySession]:
        result = await self.db.execute(
            select(CaseStudySession).order_by(CaseStudySession.updated_at.desc())
        )
        return list(result.scalars().all())

    async def delete_session(self, session_id: str) -> bool:
        session = await self.get_session(session_id)
        if not session:
            return False
        await self.db.delete(session)
        await self.db.commit()
        return True

    # -----------------------------------------------------------------
    # Greeting
    # -----------------------------------------------------------------

    async def get_greeting(self, session: CaseStudySession) -> str:
        """Return the opening assistant message for a new session."""
        greeting = await self.engine.generate_greeting()
        await self._append_message(session, "assistant", greeting)
        await self.db.commit()
        return greeting

    # -----------------------------------------------------------------
    # Message handling
    # -----------------------------------------------------------------

    async def handle_message(
        self, session: CaseStudySession, user_message: str
    ) -> dict:
        """Process a user message and return the assistant reply.

        Routes to the appropriate handler based on workflow state.
        """
        await self._append_message(session, "user", user_message)
        state = session.workflow_state

        # Route based on workflow state
        if state == WorkflowState.DRAFT_READY.value:
            result = await self._handle_draft_message(session, user_message)
        elif state == WorkflowState.REVISION.value:
            result = await self._handle_revision(session, user_message)
        elif state in {
            WorkflowState.CHECKPOINT_READY.value,
            WorkflowState.AWAITING_CONFIRMATION.value,
        }:
            result = await self._handle_checkpoint_message(session, user_message)
        elif state == WorkflowState.GENERATING.value:
            # Idempotent: generation already in progress
            reply = "The case study is currently being generated. Please wait a moment."
            result = {"reply": reply}
        else:
            # Default: interviewing
            result = await self._handle_interview_message(session, user_message)

        await self._append_message(session, "assistant", result["reply"])
        await self.db.commit()
        return result

    async def _handle_interview_message(
        self, session: CaseStudySession, user_message: str
    ) -> dict:
        output = await self.engine.process_message(
            user_message=user_message,
            project_data=session.project_data,
            interview_progress=session.interview_progress,
            conversation_history=session.conversation_history[:-1],  # Exclude the just-added user message
            last_question=session.last_question,
            last_topic=session.last_topic,
            workflow_state=session.workflow_state,
        )

        session.project_data = output["project_data"]
        session.interview_progress = output["interview_progress"]
        session.last_question = output["last_question"]
        session.last_topic = output["last_topic"]
        flag_modified(session, "project_data")
        flag_modified(session, "interview_progress")

        new_state = output["new_workflow_state"]
        if new_state != session.workflow_state:
            session.workflow_state = new_state
            # If we transitioned to checkpoint_ready, generate checkpoint
            if new_state == WorkflowState.CHECKPOINT_READY.value:
                await self._generate_and_attach_checkpoint(session)
                session.workflow_state = WorkflowState.AWAITING_CONFIRMATION.value

        return {"reply": output["reply"]}

    async def _handle_checkpoint_message(
        self, session: CaseStudySession, user_message: str
    ) -> dict:
        lower = user_message.lower().strip().rstrip(".,!?")

        # Confirmation check: use word-boundary matching so that a correction
        # message containing "yes" (e.g. "yes the client name is wrong") does
        # NOT accidentally trigger generation.
        #
        # A message is treated as a confirmation only when it is primarily a
        # confirmation signal — not when it contains correction language.
        def _is_confirmation(text: str) -> bool:
            # Short messages that are purely a confirmation signal
            if text in CONFIRMATION_SIGNALS:
                return True
            # Reject if the message also contains correction language
            correction_signals = {
                "wrong", "incorrect", "should be", "not right", "change",
                "update", "fix", "correct the", "actually", "mistake",
                "error", "instead", "replace", "amend",
            }
            if any(sig in text for sig in correction_signals):
                return False
            # Accept if the message starts with or is entirely a confirmation token
            # and is short (not a paragraph with an embedded "yes")
            confirmation_tokens = {"yes", "proceed", "confirm", "generate", "go ahead", "approve"}
            words = text.split()
            if words and words[0] in confirmation_tokens and len(words) <= 6:
                return True
            return False

        if _is_confirmation(lower):
            if session.checkpoint_confirmed:
                reply = "The case study is already being generated. Please wait."
                return {"reply": reply}

            session.checkpoint_confirmed = True
            session.project_data = confirm_all_populated_fields(session.project_data)
            flag_modified(session, "project_data")
            await self._generate_and_attach_checkpoint(session)
            session.checkpoint_confirmed = True
            session.workflow_state = WorkflowState.GENERATING.value
            await self.db.commit()

            reply = "The checkpoint is confirmed. Generating your case study now — this may take a moment."
            return {
                "reply": reply,
                "trigger_generation": True,
            }

        # Otherwise treat as a correction
        if session.checkpoint:
            pd, ip, updated = await apply_corrections(
                correction_message=user_message,
                checkpoint=session.checkpoint,
                project_data=session.project_data,
                interview_progress=session.interview_progress,
                seo_config=session.seo_config,
            )
            session.project_data = pd
            session.interview_progress = ip
            flag_modified(session, "project_data")
            flag_modified(session, "interview_progress")
            if session.seo_config:
                flag_modified(session, "seo_config")

            if updated:
                # Regenerate checkpoint from the updated structured state —
                # never from the raw correction message.
                await self._generate_and_attach_checkpoint(session)
                field_list = ", ".join(updated[:3])
                reply = (
                    f"I've updated {field_list}. Here is the revised checkpoint:\n\n"
                    + format_checkpoint_for_display(session.checkpoint)
                )
            else:
                reply = (
                    "I couldn't identify specific fields to update from that message. "
                    "Could you tell me which field you'd like to change and what the correct value is?"
                )
        else:
            await self._generate_and_attach_checkpoint(session)
            reply = format_checkpoint_for_display(session.checkpoint)

        return {"reply": reply}

    async def _handle_draft_message(
        self, session: CaseStudySession, user_message: str
    ) -> dict:
        lower = user_message.lower().strip()

        # If user explicitly asks to view/show the checkpoint
        if any(term in lower for term in {"show checkpoint", "view checkpoint", "evidence checkpoint", "regenerate the evidence checkpoint"}):
            await self._generate_and_attach_checkpoint(session)
            reply = format_checkpoint_for_display(session.checkpoint)
            return {"reply": reply}

        # Check if user asks for revisions, improvements, additions, or edits
        has_revision_intent = any(
            word in lower
            for word in {
                "revise", "change", "update", "edit", "fix", "modify",
                "improve", "regenerate", "re-generate", "redraft", "re-draft",
                "seo", "recommendation", "suggestion", "add", "remove", "delete",
                "shorten", "expand", "rewrite", "trim", "replace", "make",
                "include", "omit", "clarify", "correct", "mention", "state",
                "focus",
            }
        )

        if has_revision_intent:
            recs_to_apply = []
            if session.traditional_seo_assessment and any(
                term in lower for term in {"seo", "improvement", "suggest", "recommend"}
            ):
                raw_recs = session.traditional_seo_assessment.get("prioritised_recommendations", [])
                for r in raw_recs:
                    if isinstance(r, dict) and r.get("recommendation"):
                        rec_text = r["recommendation"]
                        if r.get("fix"):
                            rec_text += f" (Fix: {r['fix']})"
                        recs_to_apply.append(rec_text)

            instructions = user_message
            if recs_to_apply:
                rec_bullets = "\n".join(f"- {r}" for r in recs_to_apply[:5])
                instructions = (
                    f"{user_message}\n\nPlease apply the following prioritized SEO recommendations from the assessment:\n"
                    f"{rec_bullets}"
                )
                return await self._handle_revision(session, instructions)

            # Apply any concrete directive (2+ words) directly instead of deferring
            if len(user_message.strip().split()) >= 2:
                return await self._handle_revision(session, user_message)

            session.workflow_state = WorkflowState.REVISION.value
            reply = (
                "I'll revise the draft based on your feedback. "
                "What specific changes would you like me to make?"
            )
            return {"reply": reply, "workflow_state": session.workflow_state}
        elif any(word in lower for word in {"final", "approve", "publish", "done", "accept"}):
            session.workflow_state = WorkflowState.FINALISED.value
            reply = (
                "The case study has been marked as finalised. "
                "It is ready for your publishing workflow. "
                "Human review and approval is required before publication."
            )
            return {"reply": reply, "workflow_state": session.workflow_state}
        else:
            # Treat declarative feedback (4+ words, not a plain confirmation) as a revision request
            clean_msg = lower.rstrip(".,!?")
            if clean_msg not in CONFIRMATION_SIGNALS and len(user_message.strip().split()) >= 4:
                return await self._handle_revision(session, user_message)

            reply = (
                "The draft is ready for your review. "
                "You can ask me to revise specific sections, "
                "or confirm it is finalised when you are ready."
            )
            return {"reply": reply, "workflow_state": session.workflow_state}

    async def apply_revision(
        self,
        session: CaseStudySession,
        revision_instructions: str,
        *,
        extract_facts: bool = True,
        save_history: bool = True,
        history_action: str = "revised",
        recommendations_addressed: Optional[list[str]] = None,
        user_instructions: Optional[str] = None,
        commit: bool = False,
        revise_fn: Any = None,
    ) -> dict:
        """Unified revision pipeline: sync project_data + checkpoint -> revise draft -> record history."""
        if not session.draft:
            return {"draft": None, "updated_fields": [], "workflow_state": session.workflow_state}

        if save_history:
            self._archive_draft_to_history(
                session,
                action=history_action,
                recommendations_addressed=recommendations_addressed,
                user_instructions=user_instructions,
            )

        updated_fields: list[str] = []
        correction_text = (user_instructions if user_instructions is not None else revision_instructions).strip()
        if extract_facts and correction_text and session.project_data is not None:
            pd, ip, updated_fields = await apply_corrections(
                correction_message=correction_text,
                checkpoint=session.checkpoint or {},
                project_data=session.project_data,
                interview_progress=session.interview_progress or default_interview_progress(),
                seo_config=session.seo_config,
            )
            if updated_fields:
                session.project_data = pd
                session.interview_progress = ip
                flag_modified(session, "project_data")
                flag_modified(session, "interview_progress")
                if session.seo_config:
                    flag_modified(session, "seo_config")
                was_confirmed = bool(session.checkpoint_confirmed)
                await self._generate_and_attach_checkpoint(session)
                session.checkpoint_confirmed = was_confirmed

        rev_callable = revise_fn or revise_case_study
        revised = await rev_callable(
            current_content=session.draft.get("content", ""),
            revision_instructions=revision_instructions,
            project_data=session.project_data,
            seo_config=session.seo_config or {},
            existing_metadata=session.draft.get("seo_metadata"),
            existing_briefs=session.draft.get("image_briefs"),
        )
        session.draft = revised
        session.traditional_seo_assessment = None
        session.workflow_state = WorkflowState.DRAFT_READY.value
        flag_modified(session, "draft")
        flag_modified(session, "traditional_seo_assessment")

        if commit:
            await self.db.commit()

        return {
            "draft": revised,
            "updated_fields": updated_fields,
            "workflow_state": session.workflow_state,
            "draft_history_count": len(session.draft_history or []),
        }

    async def _handle_revision(
        self, session: CaseStudySession, user_message: str
    ) -> dict:
        if not session.draft:
            reply = "No draft found to revise. Let me regenerate the case study."
            return {"reply": reply, "workflow_state": session.workflow_state}

        res = await self.apply_revision(session, user_message, commit=False)
        revised = res["draft"]
        updated_fields = res["updated_fields"]

        sync_note = (
            f"Updated project details ({', '.join(updated_fields)}) and applied your revisions."
            if updated_fields
            else "I've applied your revisions."
        )
        validation_summary = _summarise_validation(revised.get("validation", {}))
        reply = f"{sync_note} The updated draft is ready for review."
        if validation_summary:
            reply += f"\n\n{validation_summary}"
        return {
            "reply": reply,
            "draft_updated": True,
            "checkpoint_updated": bool(updated_fields),
            "workflow_state": res["workflow_state"],
        }

    # -----------------------------------------------------------------
    # Checkpoint
    # -----------------------------------------------------------------

    async def _generate_and_attach_checkpoint(self, session: CaseStudySession) -> None:
        checkpoint = generate_checkpoint(
            project_data=session.project_data,
            interview_progress=session.interview_progress,
            seo_config=session.seo_config or {},
        )
        session.checkpoint = checkpoint
        session.checkpoint_confirmed = False
        flag_modified(session, "checkpoint")

    async def get_checkpoint(self, session: CaseStudySession) -> Optional[dict]:
        if not session.checkpoint:
            if can_checkpoint(session.workflow_state) or InterviewEngine:
                await self._generate_and_attach_checkpoint(session)
                await self.db.commit()
        return session.checkpoint

    # -----------------------------------------------------------------
    # Generation
    # -----------------------------------------------------------------

    def _archive_draft_to_history(
        self,
        session: CaseStudySession,
        action: str,
        **extra: Any,
    ) -> None:
        """Archive the current draft and its SEO assessment into draft_history."""
        if not session.draft:
            return
        history = list(session.draft_history or [])
        entry: dict[str, Any] = {
            "version": len(history) + 1,
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "draft": session.draft,
            "traditional_seo_assessment": session.traditional_seo_assessment,
            "action": action,
        }
        for key, val in extra.items():
            if val is not None:
                entry[key] = val
        history.append(entry)
        session.draft_history = history
        flag_modified(session, "draft_history")

    async def generate(self, session: CaseStudySession) -> dict:
        """Trigger case study generation (initial or forced regeneration). Called explicitly by the API."""
        if not session.checkpoint_confirmed and session.workflow_state != WorkflowState.GENERATING.value:
            raise ValueError("Checkpoint must be confirmed before generating.")
        if session.workflow_state == WorkflowState.FINALISED.value:
            raise ValueError("Cannot regenerate a finalised case study.")

        previous_state = session.workflow_state
        session.workflow_state = WorkflowState.GENERATING.value
        session.project_data = confirm_all_populated_fields(session.project_data)
        flag_modified(session, "project_data")

        # Sync interview seo_keywords into seo_config unless user explicitly overrode SEO settings
        seo_cfg = dict(session.seo_config or {})
        if session.project_data.get("seo_keywords") and (
            not seo_cfg.get("primary_keyword") or seo_cfg.get("keyword_source") == "interview"
        ):
            raw_kws = session.project_data["seo_keywords"]
            if raw_kws and raw_kws not in {"__declined__", "none", "n/a"}:
                from app.services.seo.seo_service import _clean_keyword_list
                parts = _clean_keyword_list(raw_kws)
                if parts:
                    seo_cfg["primary_keyword"] = parts[0]
                    seo_cfg["keyword_source"] = "interview"
                    seo_cfg["secondary_keywords"] = parts[1:4] if len(parts) > 1 else []
                    session.seo_config = seo_cfg
                    flag_modified(session, "seo_config")

        await self.db.commit()

        try:
            draft = await generate_case_study(
                project_data=session.project_data,
                seo_config=session.seo_config or {},
                conversation_history=session.conversation_history,
                custom_template=session.custom_template,
            )
        except Exception:
            if session.draft:
                session.workflow_state = (
                    previous_state
                    if previous_state in {WorkflowState.DRAFT_READY.value, WorkflowState.REVISION.value}
                    else WorkflowState.DRAFT_READY.value
                )
            elif previous_state != WorkflowState.GENERATING.value:
                session.workflow_state = previous_state
            else:
                session.workflow_state = WorkflowState.AWAITING_CONFIRMATION.value
            await self.db.commit()
            raise

        if session.draft:
            self._archive_draft_to_history(
                session,
                action="regenerated",
                custom_template_used=bool(session.custom_template),
            )
            session.traditional_seo_assessment = None
            flag_modified(session, "traditional_seo_assessment")

        session.draft = draft
        session.workflow_state = WorkflowState.DRAFT_READY.value
        flag_modified(session, "draft")
        await self.db.commit()
        return draft

    # -----------------------------------------------------------------
    # Document processing
    # -----------------------------------------------------------------

    async def process_document(
        self,
        session: CaseStudySession,
        filename: str,
        content: bytes,
    ) -> dict:
        """Process an uploaded document and merge extracted info."""
        text = await asyncio.to_thread(extract_text, filename, content)
        if not text.strip():
            return {"message": "No text could be extracted from the document.", "updated_fields": []}

        is_audit = detect_seo_audit(filename, text)

        if is_audit:
            audit_issues = extract_seo_audit_issues(text)
            seo_config = dict(session.seo_config or {})
            seo_config["audit_issues"] = audit_issues
            session.seo_config = seo_config
            flag_modified(session, "seo_config")

            doc_meta = {
                "filename": filename,
                "type": "seo_audit",
                "text_length": len(text),
            }
            docs = list(session.uploaded_documents or [])
            docs.append(doc_meta)
            session.uploaded_documents = docs
            flag_modified(session, "uploaded_documents")
            await self.db.commit()
            return {
                "message": f"SEO audit report '{filename}' processed. {len(audit_issues.get('site_wide', []))} issues identified.",
                "audit_issues": audit_issues,
                "updated_fields": [],
            }

        # Regular document — extract project information
        updates = await extract_from_document(
            filename=filename,
            text=text,
            existing_project_data=session.project_data,
        )

        from app.services.interview_state import InterviewStateManager
        updated_fields = InterviewStateManager.apply_updates(
            session.project_data,
            session.interview_progress,
            {k: v for k, v in updates.items() if v and v != "__declined__"},
            source=filename,
        )
        flag_modified(session, "project_data")
        flag_modified(session, "interview_progress")

        doc_meta = {
            "filename": filename,
            "type": "project_document",
            "text_length": len(text),
            "extracted_fields": updated_fields,
        }
        docs = list(session.uploaded_documents or [])
        docs.append(doc_meta)
        session.uploaded_documents = docs
        flag_modified(session, "uploaded_documents")
        await self.db.commit()

        return {
            "message": f"Document '{filename}' processed. {len(updated_fields)} field(s) updated.",
            "updated_fields": updated_fields,
        }

    # -----------------------------------------------------------------
    # SEO
    # -----------------------------------------------------------------

    async def update_seo_config(
        self, session: CaseStudySession, seo_updates: dict
    ) -> dict:
        config = dict(session.seo_config or {})
        config.update(seo_updates)
        session.seo_config = config
        await self.db.commit()
        return config

    async def get_keyword_suggestions(self, session: CaseStudySession) -> dict:
        return await suggest_keywords(session.project_data, session.seo_config or {})

    # -----------------------------------------------------------------
    # Draft editing
    # -----------------------------------------------------------------

    async def update_draft_content(
        self, session: CaseStudySession, new_content: str
    ) -> dict:
        if not session.draft:
            session.draft = {}
        draft = dict(session.draft)
        draft["content"] = new_content
        draft["word_count"] = len(new_content.split())
        session.draft = draft

        from app.services.seo.seo_service import generate_seo_metadata
        from app.services.validation import validate_case_study
        seo = generate_seo_metadata(session.project_data, session.seo_config or {})
        validation = validate_case_study(draft, seo)
        draft["validation"] = {
            "valid": validation.valid,
            "warnings": validation.warnings,
            "errors": validation.errors,
            "unconfirmed_claims": validation.unconfirmed_claims,
            "seo_issues": validation.seo_issues,
        }
        session.draft = draft
        await self.db.commit()
        return draft

    # -----------------------------------------------------------------
    # Helpers
    # -----------------------------------------------------------------

    async def _append_message(
        self, session: CaseStudySession, role: str, content: str
    ) -> None:
        history = list(session.conversation_history or [])
        history.append({
            "role": role,
            "content": content,
            "timestamp": datetime.now(timezone.utc).isoformat(),
        })
        session.conversation_history = history

    async def update_session_title(self, session: CaseStudySession, title: str) -> None:
        session.title = title[:255]
        await self.db.commit()


def _summarise_validation(validation: dict) -> str:
    warnings = validation.get("warnings", [])
    errors = validation.get("errors", [])
    if not warnings and not errors:
        return ""
    lines = []
    if errors:
        lines.append(f"**{len(errors)} issue(s) to address:**")
        lines.extend(f"- {e}" for e in errors[:3])
    if warnings:
        lines.append(f"**{len(warnings)} warning(s):**")
        lines.extend(f"- {w}" for w in warnings[:3])
    return "\n".join(lines)
