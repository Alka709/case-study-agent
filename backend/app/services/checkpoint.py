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
import re
from typing import Any, Optional

from app.services.extraction import extract_corrections
from app.services.interview_state import (
    INTERVIEW_TOPICS,
    OPTIONAL_TOPICS,
    InterviewStateManager,
    TopicState,
)

logger = logging.getLogger(__name__)

# Fields that require user confirmation before publication (presented at checkpoint)
VERIFICATION_REQUIRED_FIELDS = {
    "results_quantitative",
    "client_feedback",
    "client_name",
    "client_naming_permission",
}

AFFIRMATIVE_PERMISSION_VALUES = {
    True, "true", "yes", "confirmed", "approved", "granted", "permitted", "public"
}


def confirm_all_populated_fields(project_data: dict) -> dict:
    """Explicitly confirm ALL populated information collected in project_data.

    When the user confirms the checkpoint ('Confirm and Generate'), treat this as
    explicit confirmation of all information collected during the interview and
    presented at the checkpoint, including:
      - results_quantitative
      - client_feedback
      - client_name
      - client_naming_permission
      - All other populated fields.

    Updates their evidence status to 'user_confirmed'.
    Preserves editorial accuracy: empty/None or declined fields are NOT modified
    or invented.
    """
    evidence = project_data.setdefault("_evidence", {})
    sources = project_data.setdefault("_sources", {})
    for topic in INTERVIEW_TOPICS:
        val = project_data.get(topic)
        if val is not None and val != "__declined__":
            evidence[topic] = "user_confirmed"
            if topic not in sources:
                sources[topic] = "user_confirmed"
    return project_data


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

        # "user_confirmed" or "verified" evidence is treated as confirmed across all fields.
        # No hardcoded exceptions prevent populated fields from becoming user-confirmed.
        if ev_level in {"verified", "user_confirmed"}:
            verified[topic] = {"value": value, "source": sources.get(topic, "user")}
        else:
            unverified[topic] = {
                "value": value,
                "source": sources.get(topic, "user"),
                "note": "[CONFIRM]",
            }

    # SEO section
    primary_kw = seo_config.get("primary_keyword")
    kw_source = seo_config.get("keyword_source", "not set")
    secondary_kws = list(seo_config.get("secondary_keywords", []))

    if (not primary_kw or kw_source == "interview") and project_data.get("seo_keywords"):
        raw_keywords = project_data["seo_keywords"]
        if raw_keywords and raw_keywords not in {"__declined__", "none", "n/a"}:
            from app.services.seo.seo_service import _clean_keyword_list
            parts = _clean_keyword_list(raw_keywords)
            if parts:
                primary_kw = parts[0]
                kw_source = "interview"
                if len(parts) > 1 and (not secondary_kws or seo_config.get("keyword_source") == "interview"):
                    secondary_kws = parts[1:4]

    seo_section = {
        "primary_keyword": primary_kw,
        "secondary_keywords": secondary_kws,
        "source": kw_source,
    }

    # Permissions
    perm = project_data.get("client_naming_permission")
    is_public = False
    if perm is not None:
        if isinstance(perm, bool):
            is_public = perm
        elif isinstance(perm, str):
            clean_perm = perm.strip().lower()
            is_public = clean_perm in AFFIRMATIVE_PERMISSION_VALUES or any(
                clean_perm.startswith(prefix) for prefix in ("yes", "true", "confirm", "approv", "grant")
            )

    permissions = {
        "client_naming": perm,
        "public_ready": is_public,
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
    seo_config: Optional[dict] = None,
) -> tuple[dict, dict, list[str]]:
    """Parse and apply checkpoint corrections and confirmations.

    Corrections are applied only to the fields explicitly named or confirmed in the
    correction message. The function enforces:
    - Normalisation of technology stack and booleans.
    - Promotes unverified or missing fields to 'user_confirmed' when confirmed or provided.
    - Synchronises SEO keywords if updated.
    - Rejects identical values for fields that are ALREADY verified.

    Returns:
        (updated_project_data, updated_interview_progress, list_of_updated_fields)
    """
    # Layer 1: LLM-based field-specific extraction
    updates = await extract_corrections(correction_message, checkpoint, project_data)

    unverified_fields = set(checkpoint.get("unverified", {}).keys())
    missing_fields = set(checkpoint.get("missing", {}).keys())

    updated_fields = []
    for field, value in updates.items():
        if field.startswith("_") or field not in INTERVIEW_TOPICS:
            continue
        if value is None:
            continue

        existing = project_data.get(field)
        is_same_val = existing is not None and str(existing).strip() == str(value).strip()

        # Reject unchanged values — no silent no-op rewrites
        # If the value is identical to what's already stored, it is not an update/correction.
        if is_same_val:
            logger.debug("Skipping no-op correction for '%s' (value unchanged)", field)
            continue

        # Normalise tech stack if field is tech_stack
        if field == "tech_stack" and isinstance(value, str):
            from app.services.extraction import normalise_tech_stack
            value = normalise_tech_stack(value)

        # Normalise client_naming_permission boolean
        if field == "client_naming_permission":
            if isinstance(value, str):
                v_lower = value.lower().strip()
                if any(v_lower.startswith(w) for w in ("true", "yes", "confirm", "approv", "grant")):
                    value = True
                elif any(v_lower.startswith(w) for w in ("false", "no", "anon", "decline")):
                    value = False

        # Layer 2b: Choose the correct evidence level.
        # User corrections and confirmations promote fields to 'user_confirmed'.
        # No hardcoded exceptions prevent fields from becoming user-confirmed.
        evidence_level = "user_confirmed"

        InterviewStateManager.set_field(
            project_data, field, value,
            evidence_level=evidence_level,
            source="user_correction",
        )
        InterviewStateManager.mark_topic(interview_progress, field, TopicState.COMPLETED)
        updated_fields.append(field)

        # Sync SEO keywords if seo_config provided
        if field == "seo_keywords" and seo_config is not None:
            from app.services.seo.seo_service import _clean_keyword_list
            cleaned = _clean_keyword_list(value)
            if cleaned:
                if not seo_config.get("primary_keyword") or seo_config.get("keyword_source") == "interview":
                    seo_config["primary_keyword"] = cleaned[0]
                    seo_config["keyword_source"] = "interview"
                if len(cleaned) > 1 and (
                    not seo_config.get("secondary_keywords") or seo_config.get("keyword_source") == "interview"
                ):
                    seo_config["secondary_keywords"] = cleaned[1:4]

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
