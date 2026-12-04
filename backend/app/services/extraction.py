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
For declined/N/A fields—including indirect or conversational negative answers to the previous question (e.g., "focused purely on delivery" for discovery_advice, "didn't evaluate others" for alternatives_considered, or "no quotes available" for client_feedback)—set the value to "__declined__".
Do NOT invent or assume values not stated.

Special rule for project_name: If the previous question asked for the working name or title of the
project and the user's reply is a short phrase (not a sentence of explanation), treat the entire
reply as the project_name value. If the reply indicates they don't know yet, are skipping, or is
vague (e.g. "skip", "not sure", "TBD", "undecided", "I haven't decided"), set it to "__declined__"
instead.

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
- supporting_materials: string — any additional project context, details, or content the user wants added to the draft that was not covered by other fields (preserve any 'illustrative' or 'not verified' caveats verbatim)
- seo_keywords: string — target SEO keywords mentioned
- _proceed_to_checkpoint: boolean — set to true ONLY if the user clearly wants to stop answering questions and move directly to the Evidence Checkpoint / case study generation (e.g., agreeing when asked whether to proceed, asking to use what has been collected so far, or saying they are done and want to draft now); otherwise omit
"""

# ---------------------------------------------------------------------------
# Correction extraction schema — deliberately narrower.
# No "any fields you can extract" directive.  The model must only return
# fields that are explicitly corrected in the message.
# ---------------------------------------------------------------------------
_CORRECTION_SCHEMA = """
Return a JSON object containing the fields the user is correcting, providing, confirming, or updating.

Rules:
- If the user provides or updates a value (e.g. "client name is Acme Corp", "timeline was 4 months"), return {"field": "new value"}.
- If the user provides a previously missing field, return {"field": "value"}.
- If the user confirms a field (e.g. "client name Acme is confirmed", "yes the metrics are correct", "I confirm naming permission"), return the field and its confirmed value (or true for permissions).
- For client_naming_permission: return true if approved/permitted/confirmed, or false if anonymous/declined.
- For tech_stack: return the full updated tech stack or newly added technologies.
- For seo_keywords: return the primary/secondary keywords mentioned.
- If the user says "keep Challenge and Solution separate", return {} — that is a meta-instruction, not a field value.
- Do NOT copy the entire user message as a field value.
- Return {} if nothing is being corrected, confirmed, or updated.

Valid fields:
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
    """Extract field-specific corrections or confirmations from a checkpoint correction message.

    Args:
        correction_message: The user's correction or confirmation text.
        checkpoint:         The current checkpoint dict (sections: verified, unverified,
                            missing, declined, seo, permissions).
        existing_project_data: Current project state.

    Returns:
        A dict of {field: new_or_confirmed_value}.
    """
    # Build list of unverified and missing topics for confirmation detection
    unverified_fields = set(checkpoint.get("unverified", {}).keys())
    missing_fields = set(checkpoint.get("missing", {}).keys())
    declined_fields = set(checkpoint.get("declined", {}).keys())
    
    # Check if client naming is pending confirmation
    perm_info = checkpoint.get("permissions", {})
    if not perm_info.get("public_ready"):
        unverified_fields.add("client_naming_permission")

    # Build list of in-scope fields from checkpoint
    in_scope_fields: list[str] = []
    for section in ("verified", "unverified", "missing", "declined"):
        in_scope_fields.extend(checkpoint.get(section, {}).keys())
    # Add permissions and seo if present
    if "permissions" in checkpoint:
        in_scope_fields.append("client_naming_permission")
    if "seo" in checkpoint:
        in_scope_fields.append("seo_keywords")

    seen: set[str] = set()
    unique_in_scope: list[str] = []
    for f in in_scope_fields:
        if f not in seen and f in INTERVIEW_TOPICS:
            seen.add(f)
            unique_in_scope.append(f)

    # If checkpoint didn't have sections populated, include all INTERVIEW_TOPICS
    if not unique_in_scope:
        unique_in_scope = list(INTERVIEW_TOPICS)

    fields_str = ", ".join(unique_in_scope)
    unverified_list = [f for f in unique_in_scope if f in unverified_fields]
    unverified_note = f"\nFields pending confirmation [CONFIRM]: {', '.join(unverified_list)}" if unverified_list else ""

    prompt = f"""The user is reviewing their case study evidence checkpoint and providing corrections, confirmations, or additional details.

User message:
"{correction_message}"

Fields in scope for this checkpoint:
{fields_str}{unverified_note}

Instructions:
1. Extract any field values that the user is explicitly correcting, providing, or confirming.
2. For fields pending confirmation [CONFIRM]: if the user confirms them (e.g. "client name is confirmed"), return the field and its confirmed value.
3. For client_naming_permission: if approved or confirmed, return {{"client_naming_permission": true}}. If anonymous/declined, return {{"client_naming_permission": false}}.
4. For tech_stack: if new technologies are mentioned, return the updated or additional technologies.
5. If nothing is being corrected, confirmed, or updated, return {{}}.
"""

    raw_updates = await structured_extraction(prompt, _CORRECTION_SCHEMA)

    # --- Post-extraction safety filter ---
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

        # Normalise boolean for client_naming_permission
        if field == "client_naming_permission":
            if isinstance(value, str):
                v_lower = value.lower().strip()
                if any(v_lower.startswith(w) for w in ("true", "yes", "confirm", "approv", "grant")):
                    value = True
                elif any(v_lower.startswith(w) for w in ("false", "no", "anon", "decline")):
                    value = False
            clean[field] = value
            continue

        str_value = str(value).strip()

        # Reject if value matches the whole correction message (re-emission)
        if str_value.lower() == correction_lower:
            logger.warning(
                "Rejected correction for '%s': value is the full correction message", field
            )
            continue

        # Clean meta-instruction prefixes if present rather than outright rejecting
        # e.g., "Please note that the timeline is 4 months" -> "4 months"
        clean_value = _INSTRUCTION_PATTERNS.sub("", str_value).strip()
        # Clean leading punctuation or common filler words
        clean_value = re.sub(r"^(that|is|was|to|for|:)\s*", "", clean_value, flags=re.IGNORECASE).strip()
        if not clean_value and _INSTRUCTION_PATTERNS.search(str_value):
            logger.warning(
                "Rejected correction for '%s': value was purely an instruction: %s",
                field,
                str_value[:80],
            )
            continue
        elif clean_value:
            # Use the cleaned value if the original had an instruction prefix
            value = clean_value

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
