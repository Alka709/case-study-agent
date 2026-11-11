"""Context-aware information extraction from user messages.

Extraction is performed via a structured LLM call with an explicit schema.
It is context-aware: it receives the previous question, conversation history
and existing project data so it can resolve short answers like "yes", "no",
"skip" and "not applicable".

The result is a dict of {field: value} updates to apply to project_data.

CORRECTION EXTRACTION — design notes
--------------------------------------
The normal extraction schema ("Return a JSON object with *any* of these
fields…") must NOT be reused for checkpoint corrections.  That directive
instructs the model to scan for all extractable information, which causes
it to re-emit existing values alongside the corrected ones.

`extract_corrections` therefore uses a purpose-built prompt that:
  1. Names only the fields that appear in the correction message.
  2. Never includes the full existing project state (avoids re-emission).
  3. Instructs the model to return {} when nothing is explicitly corrected.
  4. Excludes instruction / meta text from storage ("Keep X and Y separate"
     is an instruction, not a field value).

The caller (`apply_corrections` in checkpoint.py) adds a second layer of
defence: it rejects values that are identical to the existing value, values
that are suspiciously similar to the raw correction message, and values
that look like instructions rather than factual content.
"""

from __future__ import annotations

import json
import logging
import re
from typing import Any

from app.services.interview_state import INTERVIEW_TOPICS, OPTIONAL_TOPICS
from app.services.llm_client import structured_extraction

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Schema used only for the normal interview extraction path.
# This schema uses "any fields you can extract" — appropriate because the
# user is freely answering interview questions, not correcting a checkpoint.
# ---------------------------------------------------------------------------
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
- tech_stack: string — technologies, platforms, tools used (preserve specific service names; normalise duplicates e.g. "Node" → "Node.js", keep "AWS S3" not just "AWS")
- results_quantitative: string — measurable outcomes with numbers
- results_qualitative: string — qualitative improvements or outcomes
- client_feedback: string — testimonial, quote or feedback from the client
- supporting_materials: string — documents, diagrams, screenshots mentioned
- seo_keywords: string — target SEO keywords mentioned
"""

# ---------------------------------------------------------------------------
# Correction extraction schema — deliberately narrower.
# No "any fields you can extract" directive.  The model must only return
# fields that are explicitly corrected in the message.
# ---------------------------------------------------------------------------
_CORRECTION_SCHEMA = """
Return a JSON object containing ONLY the fields the user is explicitly correcting or providing new values for.

Rules:
- If the user says "the client name should be X", return ONLY {"client_name": "X"}.
- If the user says "keep Challenge and Solution separate", return {} — that is an instruction, not a field value.
- If the user restates an existing value without changing it, return {} for that field.
- Do NOT copy the correction message text into multiple fields.
- Do NOT populate fields that are not explicitly mentioned in the correction.
- Do NOT store meta-instructions, formatting requests, or conversational acknowledgements as field values.
- Return {} if nothing is being corrected.

Valid fields (return only those being corrected):
- project_name
- target_audience
- client_name
- client_industry
- client_geography
- client_naming_permission
- business_challenge
- existing_processes
- operational_consequences
- discovery_advice
- alternatives_considered
- solution_description
- key_functionalities
- tech_stack
- results_quantitative
- results_qualitative
- client_feedback
- supporting_materials
- seo_keywords
"""

# Phrases that indicate the message is an instruction / meta-comment, not a fact.
# If a field value matches any of these patterns, it must be rejected.
_INSTRUCTION_PATTERNS = re.compile(
    r"(keep .+ separate|please (update|change|correct|fix)|"
    r"should be (kept|separate|distinct)|don'?t (mix|combine|merge)|"
    r"make sure|ensure that|note that|remember to|please note)",
    re.IGNORECASE,
)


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
    existing_summary = {
        k: v
        for k, v in existing_project_data.items()
        if not k.startswith("_") and v is not None
    }

    history_text = ""
    for msg in recent_history[-6:]:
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

    Design constraints (see module docstring):
    - Uses a correction-specific schema with no broad "extract any field" directive.
    - Does NOT include the full existing project state in the prompt.
    - Passes only the field names currently in the checkpoint so the model
      knows what exists without being handed values it can re-emit.
    - Post-processes the result to remove instruction-like values and
      values that are identical to what is already stored.

    Args:
        correction_message: The user's correction text.
        checkpoint:         The current checkpoint dict (used to identify
                            which fields are in scope, not passed verbatim).
        existing_project_data: Current project state (used for diff check only,
                            not included in the extraction prompt).

    Returns:
        A dict of {field: new_value} for explicitly corrected fields only.
    """
    # Build a minimal list of field names currently in the checkpoint so the
    # model knows the vocabulary without seeing the values (which cause re-emission).
    in_scope_fields: list[str] = []
    for section in ("verified", "unverified"):
        in_scope_fields.extend(checkpoint.get(section, {}).keys())
    # Deduplicate while preserving order
    seen: set[str] = set()
    unique_in_scope: list[str] = []
    for f in in_scope_fields:
        if f not in seen:
            seen.add(f)
            unique_in_scope.append(f)

    scope_note = ""
    if unique_in_scope:
        scope_note = (
            f"\nFields currently in the checkpoint: {', '.join(unique_in_scope)}\n"
            "Only return fields from this list that the correction explicitly changes."
        )

    prompt = f"""The user is reviewing their case study checkpoint and providing a correction.

Correction message: {correction_message}
{scope_note}

Return ONLY the fields that are being explicitly corrected with their new values.
If nothing is being corrected, return {{}}."""

    raw_updates = await structured_extraction(prompt, _CORRECTION_SCHEMA)

    # --- Post-extraction safety filter ---
    # Reject values that are identical to existing, instruction-like, or
    # suspiciously long copies of the correction message itself.
    existing_non_private = {
        k: v
        for k, v in existing_project_data.items()
        if not k.startswith("_") and v is not None
    }
    correction_lower = correction_message.lower().strip()

    clean: dict[str, Any] = {}
    for field, value in raw_updates.items():
        if field not in INTERVIEW_TOPICS:
            continue
        if value is None:
            continue

        str_value = str(value).strip()

        # Reject if value matches the whole correction message (re-emission)
        if str_value.lower() == correction_lower:
            logger.warning(
                "Rejected correction for '%s': value is the full correction message", field
            )
            continue

        # Reject if value looks like a meta-instruction
        if _INSTRUCTION_PATTERNS.search(str_value):
            logger.warning(
                "Rejected correction for '%s': value looks like an instruction: %s",
                field,
                str_value[:80],
            )
            continue

        # Reject if value is identical to what is already stored (no actual change)
        existing_val = existing_non_private.get(field)
        if existing_val is not None and str(existing_val).strip() == str_value:
            logger.debug("Skipping no-op correction for '%s' (value unchanged)", field)
            continue

        clean[field] = value

    return clean


def normalise_tech_stack(raw: str) -> str:
    """Normalise common technology name variants without discarding information.

    Rules:
    - "Node" → "Node.js" (but only as a standalone term)
    - Preserves specific service names: "AWS S3" stays "AWS S3", not collapsed to "AWS"
    - Splits comma/slash-separated lists and normalises each entry individually
    - Removes exact duplicates after normalisation

    Args:
        raw: A free-text technology stack string.

    Returns:
        A normalised, deduplicated technology stack string.
    """
    if not raw:
        return raw

    # Split on common separators
    entries = re.split(r"[,;/\n]+", raw)
    normalised: list[str] = []
    seen_lower: set[str] = set()

    for entry in entries:
        entry = entry.strip()
        if not entry:
            continue

        # Apply name normalisations
        entry = _normalise_tech_name(entry)

        entry_lower = entry.lower()
        if entry_lower not in seen_lower:
            seen_lower.add(entry_lower)
            normalised.append(entry)

    return ", ".join(normalised)


# Map of (pattern, replacement) for technology name normalisation.
# Uses word-boundary matching to avoid partial replacements.
_TECH_NORMALISATIONS: list[tuple[re.Pattern, str]] = [
    # Node.js variants — standalone "Node" or "NodeJS" → "Node.js"
    (re.compile(r"\bNodeJS\b", re.IGNORECASE), "Node.js"),
    (re.compile(r"\bNode\.JS\b", re.IGNORECASE), "Node.js"),
    (re.compile(r"\bNode\b(?!\.js)", re.IGNORECASE), "Node.js"),
    # React variants
    (re.compile(r"\bReactJS\b", re.IGNORECASE), "React"),
    (re.compile(r"\bReact\.js\b", re.IGNORECASE), "React"),
    # Vue variants
    (re.compile(r"\bVueJS\b", re.IGNORECASE), "Vue.js"),
    (re.compile(r"\bVue\b(?!\.js)", re.IGNORECASE), "Vue.js"),
    # PostgreSQL variants
    (re.compile(r"\bPostgres\b(?!QL)", re.IGNORECASE), "PostgreSQL"),
    # Typescript
    (re.compile(r"\bTypeScript\b", re.IGNORECASE), "TypeScript"),
    (re.compile(r"\bTS\b"), "TypeScript"),
    # Javascript
    (re.compile(r"\bJavascript\b", re.IGNORECASE), "JavaScript"),
    (re.compile(r"\bJS\b"), "JavaScript"),
]


def _normalise_tech_name(name: str) -> str:
    """Apply normalisation rules to a single technology name."""
    for pattern, replacement in _TECH_NORMALISATIONS:
        name = pattern.sub(replacement, name)
    return name.strip()
