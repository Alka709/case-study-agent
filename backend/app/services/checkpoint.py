"""Evidence checkpoint generation and correction handling.

The checkpoint separates:
  1. Verified facts
  2. Unverified claims [CONFIRM]
  3. Missing information
  4. Declined / N/A topics
  5. SEO keywords
  6. Client naming permissions
  7. Remaining clarification requirements

Corrections are applied per-field. The entire correction message is never
dumped into multiple fields.
"""

from __future__ import annotations

import logging
from typing import Any, Optional

from app.services.extraction import extract_corrections
from app.services.interview_state import (
    INTERVIEW_TOPICS,
    OPTIONAL_TOPICS,
    InterviewStateManager,
    TopicState,
)

logger = logging.getLogger(__name__)

# Fields that require extra scrutiny before treating as verified
VERIFICATION_REQUIRED_FIELDS = {
    "results_quantitative",
    "client_feedback",
    "client_name",
    "client_naming_permission",
}


def generate_checkpoint(
    project_data: dict,
    interview_progress: dict,
    seo_config: dict,
) -> dict:
    """Build the structured evidence checkpoint from project state.

    Returns a dict with sections: verified, unverified, missing,
    declined, seo, permissions, clarifications_needed.
    """
    evidence = project_data.get("_evidence", {})
    sources = project_data.get("_sources", {})

    verified = {}
    unverified = {}
    missing = {}
    declined = {}

    for topic in INTERVIEW_TOPICS:
        value = project_data.get(topic)
        topic_state = InterviewStateManager.get_topic_state(interview_progress, topic)

        if topic_state == TopicState.DECLINED.value:
            declined[topic] = "Not provided / not applicable"
            continue

        if value is None:
            if topic not in OPTIONAL_TOPICS:
                missing[topic] = "Not yet collected"
            else:
                declined[topic] = "Optional — not provided"
            continue

        ev_level = evidence.get(topic, "unverified")
        is_high_risk = topic in VERIFICATION_REQUIRED_FIELDS

        if ev_level == "verified" and not is_high_risk:
            verified[topic] = {"value": value, "source": sources.get(topic, "user")}
        else:
            unverified[topic] = {
                "value": value,
                "source": sources.get(topic, "user"),
                "note": "[CONFIRM]" if is_high_risk else "[CONFIRM]",
            }

    # SEO section
    seo_section = {
        "primary_keyword": seo_config.get("primary_keyword"),
        "secondary_keywords": seo_config.get("secondary_keywords", []),
        "source": seo_config.get("keyword_source", "not set"),
    }

    # Permissions
    perm = project_data.get("client_naming_permission")
    permissions = {
        "client_naming": perm,
        "public_ready": perm in {True, "yes", "confirmed", "approved"},
    }

    # Clarifications needed (high-priority missing or unverified)
    clarifications = []
    if missing.get("business_challenge"):
        clarifications.append("Business challenge is missing.")
    if missing.get("solution_description"):
        clarifications.append("Solution description is missing.")
    if unverified.get("results_quantitative"):
        clarifications.append(
            "Quantitative results require confirmation before publication."
        )
    if perm is None:
        clarifications.append("Client naming permission has not been confirmed.")

    return {
        "verified": verified,
        "unverified": unverified,
        "missing": missing,
        "declined": declined,
        "seo": seo_section,
        "permissions": permissions,
        "clarifications_needed": clarifications,
        "ready_to_generate": len(missing) == 0 or all(
            t in OPTIONAL_TOPICS for t in missing
        ),
    }


async def apply_corrections(
    correction_message: str,
    checkpoint: dict,
    project_data: dict,
    interview_progress: dict,
) -> tuple[dict, dict, list[str]]:
    """Parse and apply checkpoint corrections.

    Returns:
        (updated_project_data, updated_interview_progress, list_of_updated_fields)
    """
    # Extract field-specific corrections via LLM
    updates = await extract_corrections(correction_message, checkpoint, project_data)

    updated_fields = []
    for field, value in updates.items():
        if field.startswith("_") or field not in INTERVIEW_TOPICS:
            continue
        if value is None:
            continue

        # Mark as user-confirmed since they're explicitly correcting it
        InterviewStateManager.set_field(
            project_data, field, value, evidence_level="verified", source="user_correction"
        )
        InterviewStateManager.mark_topic(interview_progress, field, TopicState.COMPLETED)
        updated_fields.append(field)

    return project_data, interview_progress, updated_fields


def format_checkpoint_for_display(checkpoint: dict) -> str:
    """Format the checkpoint as a readable Markdown-style string for chat display."""
    lines = []
    lines.append("## Evidence Checkpoint\n")
    lines.append(
        "Please review the information collected. "
        "Confirm it is correct or let me know what needs updating.\n"
    )

    if checkpoint.get("verified"):
        lines.append("### ✅ Confirmed Information")
        for field, data in checkpoint["verified"].items():
            lines.append(f"- **{_label(field)}**: {data['value']}")
        lines.append("")

    if checkpoint.get("unverified"):
        lines.append("### ⚠️ Requires Confirmation [CONFIRM]")
        for field, data in checkpoint["unverified"].items():
            lines.append(f"- **{_label(field)}**: {data['value']} *(confirm before publication)*")
        lines.append("")

    if checkpoint.get("missing") and any(
        t not in OPTIONAL_TOPICS for t in checkpoint["missing"]
    ):
        lines.append("### ❌ Missing Information")
        for field in checkpoint["missing"]:
            if field not in OPTIONAL_TOPICS:
                lines.append(f"- **{_label(field)}**: Not yet provided")
        lines.append("")

    if checkpoint.get("declined"):
        lines.append("### — Not Applicable / Declined")
        for field in checkpoint["declined"]:
            lines.append(f"- **{_label(field)}**: Not provided")
        lines.append("")

    seo = checkpoint.get("seo", {})
    if seo.get("primary_keyword"):
        lines.append("### 🔍 SEO Keywords")
        lines.append(f"- **Primary**: {seo['primary_keyword']}")
        if seo.get("secondary_keywords"):
            lines.append(f"- **Secondary**: {', '.join(seo['secondary_keywords'])}")
        lines.append("")

    perm = checkpoint.get("permissions", {})
    lines.append("### 🔒 Client Naming")
    if perm.get("public_ready"):
        lines.append("- Client may be named publicly.")
    else:
        lines.append("- Client naming permission is pending confirmation.")
    lines.append("")

    if checkpoint.get("clarifications_needed"):
        lines.append("### 📋 Outstanding Items")
        for item in checkpoint["clarifications_needed"]:
            lines.append(f"- {item}")
        lines.append("")

    if checkpoint.get("ready_to_generate"):
        lines.append(
            "\n---\n"
            'Confirm with "yes, proceed" to generate the case study, '
            "or let me know what you'd like to update."
        )
    else:
        lines.append(
            "\n---\n"
            "Some required information is still missing. "
            "Please provide the items above before I can generate the case study."
        )

    return "\n".join(lines)


def _label(field: str) -> str:
    return field.replace("_", " ").title()
