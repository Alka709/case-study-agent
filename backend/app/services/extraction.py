"""Context-aware information extraction from user messages.

Extraction is performed via a structured LLM call with an explicit schema.
It is context-aware: it receives the previous question, conversation history
and existing project data so it can resolve short answers like "yes", "no",
"skip" and "not applicable".

The result is a dict of {field: value} updates to apply to project_data.
"""

from __future__ import annotations

import json
import logging
from typing import Any

from app.services.interview_state import INTERVIEW_TOPICS, OPTIONAL_TOPICS
from app.services.llm_client import structured_extraction

logger = logging.getLogger(__name__)

FIELD_SCHEMA = """
Return a JSON object with any of these fields that can be extracted from the user message.
Only include fields where information was clearly provided or the user indicated N/A / decline.
For declined/N/A fields, set the value to "__declined__".
Do NOT invent or assume values not stated.

Fields:
- project_name: string — name or working title of the project
- target_audience: string — who the case study is written for (founder/owner vs ops leader etc.)
- client_name: string — name of the client, or anonymised descriptor e.g. "Melbourne Logistics Firm"
- client_industry: string — industry sector
- client_geography: string — geographic region/city/country
- client_naming_permission: boolean or string — whether the client can be named publicly (true/false/"anonymous"/"pending")
- business_challenge: string — the core problem the client faced
- existing_processes: string — the existing workflows or systems before Jaarvis
- operational_consequences: string — the cost or risk of the problem remaining unsolved
- discovery_advice: string — advice or recommendations Jaarvis provided during discovery
- alternatives_considered: string — alternative approaches considered and trade-offs
- solution_description: string — what Jaarvis built or implemented
- key_functionalities: string — specific features or components delivered
- tech_stack: string — technologies, platforms, tools used
- results_quantitative: string — measurable outcomes with numbers
- results_qualitative: string — qualitative improvements or outcomes
- client_feedback: string — testimonial, quote or feedback from the client
- supporting_materials: string — documents, diagrams, screenshots mentioned
- seo_keywords: string — target SEO keywords mentioned
"""


async def extract_information(
    user_message: str,
    previous_question: str,
    existing_project_data: dict,
    recent_history: list[dict],
) -> dict[str, Any]:
    """Extract structured project information from a user message.

    Args:
        user_message: The latest message from the user.
        previous_question: The last question the assistant asked.
        existing_project_data: Current collected project fields.
        recent_history: Last N conversation turns for context.

    Returns:
        A dict of field->value updates (may be empty).
        Values of "__declined__" mean the user explicitly declined/N/A.
    """
    # Build context summary
    existing_summary = {
        k: v
        for k, v in existing_project_data.items()
        if not k.startswith("_") and v is not None
    }

    history_text = ""
    for msg in recent_history[-6:]:  # Last 3 turns
        role = msg.get("role", "")
        content = msg.get("content", "")
        history_text += f"{role.upper()}: {content}\n"

    prompt = f"""Previous assistant question: {previous_question or '(none)'}

Recent conversation:
{history_text}

User's latest message: {user_message}

Already collected information:
{json.dumps(existing_summary, indent=2)}

Extract any project information the user provided above."""

    result = await structured_extraction(prompt, FIELD_SCHEMA)
    return result


async def extract_corrections(
    correction_message: str,
    checkpoint: dict,
    existing_project_data: dict,
) -> dict[str, Any]:
    """Extract field-specific corrections from a checkpoint correction message.

    This is distinct from normal extraction because corrections must be applied
    per-field without contaminating unrelated fields.
    """
    checkpoint_summary = {
        k: v
        for k, v in existing_project_data.items()
        if not k.startswith("_") and v is not None
    }

    schema = FIELD_SCHEMA + """

IMPORTANT: Only extract fields the user is explicitly correcting or updating.
If the user says "the client name should be X" only return {"client_name": "X"}.
Do not copy the correction message into every field.
"""

    prompt = f"""The user is reviewing a checkpoint summary and providing corrections.

Current collected project data:
{json.dumps(checkpoint_summary, indent=2)}

User's correction message: {correction_message}

Extract only the specific fields being corrected."""

    return await structured_extraction(prompt, schema)
