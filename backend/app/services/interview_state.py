"""Structured interview state and project data model.

This module defines:
  - TopicState: per-topic progress tracking
  - ProjectData: the full structured project information collected during the interview
  - InterviewProgress: topic-level progress tracker
  - InterviewStateManager: stateless helper that operates on the dicts stored in the DB

The state is stored as plain dicts in SQLite (JSON columns) so it
survives process restarts and is easy to inspect.
"""

from __future__ import annotations

from enum import Enum
from typing import Any, Optional


class TopicState(str, Enum):
    NOT_STARTED = "not_started"
    ASKED = "asked"
    COMPLETED = "completed"
    DECLINED = "declined"           # User explicitly said no / N/A
    NEEDS_CLARIFICATION = "needs_clarification"


# All interview dimensions we track.  Order matters: it drives the
# sequence in which questions are asked.
INTERVIEW_TOPICS = [
    "project_name",
    "target_audience",
    "client_name",
    "client_industry",
    "client_geography",
    "client_naming_permission",
    "business_challenge",
    "existing_processes",
    "operational_consequences",
    "discovery_advice",          # Optional
    "alternatives_considered",   # Optional
    "solution_description",
    "key_functionalities",
    "tech_stack",
    "seo_keywords",
    "results_quantitative",
    "results_qualitative",
    "client_feedback",           # Optional
    "supporting_materials",      # Optional
]

OPTIONAL_TOPICS = {
    "discovery_advice",
    "alternatives_considered",
    "client_feedback",
    "supporting_materials",
}


def default_project_data() -> dict:
    return {
        "project_name": None,
        "target_audience": None,
        "client_name": None,
        "client_industry": None,
        "client_geography": None,
        "client_naming_permission": None,
        "business_challenge": None,
        "existing_processes": None,
        "operational_consequences": None,
        "discovery_advice": None,
        "alternatives_considered": None,
        "solution_description": None,
        "key_functionalities": None,
        "tech_stack": None,
        "results_quantitative": None,
        "results_qualitative": None,
        "client_feedback": None,
        "supporting_materials": None,
        "seo_keywords": None,
        # Verification status per field
        "_evidence": {},
        # Source references per field (document or "user")
        "_sources": {},
    }


def default_interview_progress() -> dict:
    return {
        "topic_states": {t: TopicState.NOT_STARTED for t in INTERVIEW_TOPICS},
        "last_topic": None,
        "previously_asked": [],   # List of topics asked (for de-dupe)
        "completed_dimensions": [],
    }


class InterviewStateManager:
    """Stateless helper that mutates project_data and interview_progress dicts."""

    # -----------------------------------------------------------------
    # Topic state helpers
    # -----------------------------------------------------------------

    @staticmethod
    def mark_topic(progress: dict, topic: str, state: TopicState) -> None:
        progress.setdefault("topic_states", {})[topic] = state.value
        if state == TopicState.ASKED and topic not in progress.get("previously_asked", []):
            progress.setdefault("previously_asked", []).append(topic)
        if state in {TopicState.COMPLETED, TopicState.DECLINED}:
            dims = progress.setdefault("completed_dimensions", [])
            if topic not in dims:
                dims.append(topic)

    @staticmethod
    def get_topic_state(progress: dict, topic: str) -> str:
        return progress.get("topic_states", {}).get(topic, TopicState.NOT_STARTED.value)

    @staticmethod
    def is_topic_done(progress: dict, topic: str) -> bool:
        state = InterviewStateManager.get_topic_state(progress, topic)
        return state in {TopicState.COMPLETED.value, TopicState.DECLINED.value}

    # -----------------------------------------------------------------
    # Project data helpers
    # -----------------------------------------------------------------

    @staticmethod
    def set_field(
        project_data: dict,
        field: str,
        value: Any,
        evidence_level: str = "unverified",
        source: str = "user",
    ) -> None:
        """Set a project data field with evidence tracking."""
        if field.startswith("_"):
            return
        project_data[field] = value
        project_data.setdefault("_evidence", {})[field] = evidence_level
        project_data.setdefault("_sources", {})[field] = source

    @staticmethod
    def get_field(project_data: dict, field: str) -> Any:
        return project_data.get(field)

    @staticmethod
    def apply_updates(
        project_data: dict,
        progress: dict,
        updates: dict[str, Any],
        source: str = "user",
    ) -> list[str]:
        """Apply a dict of field->value updates atomically.

        Normalises tech_stack entries to remove duplicate names and
        standardise variants (e.g. "Node" → "Node.js") without
        discarding specific service names like "AWS S3".

        Returns the list of fields that were actually updated.
        """
        from app.services.extraction import normalise_tech_stack

        updated = []
        for field, value in updates.items():
            if field.startswith("_") or field not in INTERVIEW_TOPICS:
                continue
            if value is None:
                continue

            # Normalise technology names; merge with any existing tech_stack
            # so previously collected technologies are not discarded.
            if field == "tech_stack" and isinstance(value, str):
                existing = project_data.get("tech_stack") or ""
                if existing:
                    # Merge new entries into existing list then deduplicate
                    merged = existing + ", " + value
                    value = normalise_tech_stack(merged)
                else:
                    value = normalise_tech_stack(value)

            InterviewStateManager.set_field(project_data, field, value, source=source)
            InterviewStateManager.mark_topic(progress, field, TopicState.COMPLETED)
            updated.append(field)
        return updated

    # -----------------------------------------------------------------
    # Completion checks
    # -----------------------------------------------------------------

    @staticmethod
    def required_topics_complete(project_data: dict, progress: dict) -> bool:
        """Return True when all mandatory topics are covered."""
        mandatory = [t for t in INTERVIEW_TOPICS if t not in OPTIONAL_TOPICS]
        for topic in mandatory:
            if not InterviewStateManager.is_topic_done(progress, topic):
                # Also accept it if the data field has a non-None value
                if project_data.get(topic) is None:
                    # Do not deadlock on results_qualitative if quantitative outcomes
                    # are already populated and results_qualitative was already asked.
                    if (
                        topic == "results_qualitative"
                        and project_data.get("results_quantitative") is not None
                        and InterviewStateManager.get_topic_state(progress, topic) != TopicState.NOT_STARTED.value
                    ):
                        continue
                    return False
        return True

    @staticmethod
    def next_topic(project_data: dict, progress: dict) -> Optional[str]:
        """Return the next topic to ask about, or None if all are covered."""
        for topic in INTERVIEW_TOPICS:
            if InterviewStateManager.is_topic_done(progress, topic):
                continue
            # Skip optional topics if we still have mandatory ones outstanding
            # (optionals are covered after mandatory questions)
            if topic in OPTIONAL_TOPICS:
                mandatory_done = InterviewStateManager.required_topics_complete(
                    project_data, progress
                )
                if not mandatory_done:
                    continue
            return topic
        return None

    # -----------------------------------------------------------------
    # Evidence summary
    # -----------------------------------------------------------------

    @staticmethod
    def evidence_summary(project_data: dict) -> dict:
        """Return a dict of {field: evidence_level} for non-None fields."""
        result = {}
        evidence = project_data.get("_evidence", {})
        for field in INTERVIEW_TOPICS:
            val = project_data.get(field)
            if val is not None:
                result[field] = evidence.get(field, "unverified")
        return result
