"""SQLAlchemy ORM models for case study sessions."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy import JSON, DateTime, String, Text
from sqlalchemy.ext.mutable import MutableDict, MutableList
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


def _new_id() -> str:
    return str(uuid.uuid4())


def _now() -> datetime:
    return datetime.now(timezone.utc)


class CaseStudySession(Base):
    __tablename__ = "case_study_sessions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_new_id)
    title: Mapped[str] = mapped_column(String(255), default="New Case Study")
    workflow_state: Mapped[str] = mapped_column(String(50), default="interviewing")

    # Structured project information as JSON
    project_data: Mapped[dict] = mapped_column(MutableDict.as_mutable(JSON), default=dict)

    # Interview progress tracking
    interview_progress: Mapped[dict] = mapped_column(MutableDict.as_mutable(JSON), default=dict)

    # Conversation history (list of {role, content, timestamp})
    conversation_history: Mapped[list] = mapped_column(MutableList.as_mutable(JSON), default=list)

    # Last question the assistant asked
    last_question: Mapped[str | None] = mapped_column(Text, nullable=True)
    last_topic: Mapped[str | None] = mapped_column(String(100), nullable=True)

    # Uploaded documents metadata
    uploaded_documents: Mapped[list] = mapped_column(MutableList.as_mutable(JSON), default=list)

    # SEO configuration
    seo_config: Mapped[dict] = mapped_column(MutableDict.as_mutable(JSON), default=dict)

    # Evidence checkpoint
    checkpoint: Mapped[dict | None] = mapped_column(MutableDict.as_mutable(JSON), nullable=True)
    checkpoint_confirmed: Mapped[bool] = mapped_column(default=False)

    # Generated draft
    draft: Mapped[dict | None] = mapped_column(MutableDict.as_mutable(JSON), nullable=True)

    # SEO assessment (RankNibbler draft citability)
    seo_assessment: Mapped[dict | None] = mapped_column(MutableDict.as_mutable(JSON), nullable=True)

    # Traditional SEO assessment (Custom On-Page 9-dimension scoring engine)
    traditional_seo_assessment: Mapped[dict | None] = mapped_column(MutableDict.as_mutable(JSON), nullable=True)

    # Custom template blueprint (if uploaded by user)
    custom_template: Mapped[str | None] = mapped_column(Text, nullable=True)

    # Draft version history (preserves past drafts and their associated assessments)
    draft_history: Mapped[list] = mapped_column(MutableList.as_mutable(JSON), default=list)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, onupdate=_now
    )

    def to_summary(self) -> dict:
        return {
            "id": self.id,
            "title": self.title,
            "workflow_state": self.workflow_state,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }
