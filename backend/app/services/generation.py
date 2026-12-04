"""Case study generation service.

Generates the full case study from verified project data following
the Jaarvis case study template.  The LLM receives the full skill
system prompt plus structured project data and seo config.

Outputs:
  - Full case study content (Markdown)
  - SEO metadata
  - Image briefs
  - Validation results
"""

from __future__ import annotations

import json
import logging
import re
from typing import Any, Optional

from app.services import llm_client
from app.services.interview_state import INTERVIEW_TOPICS, OPTIONAL_TOPICS
from app.services.llm_client import chat_completion
from app.services.seo.seo_service import generate_seo_metadata
from app.services.validation import collect_deterministic_grounding_issues, validate_case_study

logger = logging.getLogger(__name__)


async def generate_case_study(
    project_data: dict,
    seo_config: dict,
    conversation_history: list[dict],
    custom_template: Optional[str] = None,
) -> dict:
    """Generate a complete, publication-ready case study.

    Returns:
        {
            "content": str (Markdown),
            "sections": dict,
            "seo_metadata": dict,
            "image_briefs": list,
            "validation": dict,
            "word_count": int,
        }
    """
    # Build SEO metadata
    seo_metadata = generate_seo_metadata(project_data, seo_config)

    # Build generation prompt
    system_suffix = _build_generation_prompt(project_data, seo_metadata, custom_template=custom_template)

    # Include recent conversation history for context
    messages = [
        {
            "role": "user",
            "content": "Please generate the complete case study now based on all the information collected.",
        }
    ]

    content = await chat_completion(
        messages=messages,
        system_suffix=system_suffix,
        temperature=0.3,
        max_tokens=8000,
        prompt_mode="draft",
    )

    # Strip any code-fence wrapper the LLM may have added (e.g. ```markdown ... ```)
    content = _strip_code_fences(content)

    # Post-generation grounding, anti-fabrication, and brand compliance pass
    content = await _verify_and_ground_draft(content, project_data, seo_metadata)

    # Ensure [CONFIRM] markers are removed for user-confirmed fields
    content = _clean_confirmed_markers(content, project_data)

    # Parse sections from the generated content
    sections = _parse_sections(content)

    # Generate image briefs
    image_briefs = _generate_image_briefs(project_data, primary_kw=seo_metadata.get("primary_keyword"))

    # Run final validation
    draft = {"content": content, "sections": sections}
    validation = validate_case_study(draft, seo_metadata, project_data=project_data)

    return {
        "content": content,
        "sections": sections,
        "seo_metadata": seo_metadata,
        "image_briefs": image_briefs,
        "validation": {
            "valid": validation.valid,
            "warnings": validation.warnings,
            "errors": validation.errors,
            "unconfirmed_claims": validation.unconfirmed_claims,
            "seo_issues": validation.seo_issues,
        },
        "word_count": len(content.split()),
    }


async def revise_case_study(
    current_content: str,
    revision_instructions: str,
    project_data: dict,
    seo_config: dict,
    existing_metadata: Optional[dict] = None,
    existing_briefs: Optional[list] = None,
    selected_recommendations: Optional[list[str]] = None,
) -> dict:
    """Apply user revision instructions to an existing draft.

    Does not restart the interview — works on the existing content only.
    """
    seo_metadata = generate_seo_metadata(project_data, seo_config)
    if existing_metadata:
        # Preserve user custom overrides while adopting enhanced titles/meta if targeted
        for k, v in existing_metadata.items():
            if k not in seo_metadata:
                seo_metadata[k] = v

    sec_kws_list = seo_metadata.get("secondary_keywords") or []
    sec_kw_str = ", ".join(sec_kws_list) if sec_kws_list else "none"

    system_suffix = f"""
You are revising an existing Jaarvis Technologies case study draft.
Apply ONLY the specific revision instructions provided.
Do not change sections not mentioned in the revision request.
Maintain all Jaarvis brand voice rules and Australian English.
STRICT EVIDENCE GROUNDING: Do not fabricate new information, implementation steps, architecture components, or numerical metrics.

Current SEO target keyword: {seo_metadata.get('primary_keyword', 'not set')}
Current secondary keywords: {sec_kw_str}

Revision instructions from reviewer: {revision_instructions}

Return the full revised case study using Markdown headings and body text.
Do NOT wrap your response in a code block or any ``` fencing — output the Markdown directly.
"""

    messages = [
        {"role": "user", "content": f"Original draft:\n\n{current_content}"},
        {"role": "user", "content": f"Please apply these revisions: {revision_instructions}"},
    ]

    content = await chat_completion(
        messages=messages,
        system_suffix=system_suffix,
        temperature=0.3,
        max_tokens=8000,
        prompt_mode="draft",
    )

    # Strip any code-fence wrapper the LLM may have added (e.g. ```markdown ... ```)
    content = _strip_code_fences(content)

    # Post-generation grounding, anti-fabrication, and brand compliance pass
    content = await _verify_and_ground_draft(content, project_data, seo_metadata)

    # Ensure [CONFIRM] markers are removed for user-confirmed fields
    content = _clean_confirmed_markers(content, project_data)

    sections = _parse_sections(content)
    draft = {"content": content, "sections": sections}
    validation = validate_case_study(draft, seo_metadata, project_data=project_data)

    return {
        "content": content,
        "sections": sections,
        "seo_metadata": seo_metadata,
        "image_briefs": _generate_image_briefs(project_data, primary_kw=seo_metadata.get("primary_keyword")),
        "validation": {
            "valid": validation.valid,
            "warnings": validation.warnings,
            "errors": validation.errors,
            "unconfirmed_claims": validation.unconfirmed_claims,
            "seo_issues": validation.seo_issues,
        },
        "word_count": len(content.split()),
    }


# -----------------------------------------------------------------
# Internal helpers
# -----------------------------------------------------------------

def _clean_confirmed_markers(content: str, project_data: dict) -> str:
    """Ensure [CONFIRM] markers are removed from draft for user-confirmed fields.

    Preserves editorial accuracy: if specific information was never provided
    (such as an omitted/pending client testimonial), the pending review marker is kept.
    All confirmed fields have their [CONFIRM] tags removed from the draft.
    """
    evidence = project_data.get("_evidence", {})

    # Check if there are any populated fields that remain unverified
    has_unverified_populated = any(
        evidence.get(k) == "unverified"
        for k, v in project_data.items()
        if not k.startswith("_") and v is not None and v != "__declined__"
    )

    if not has_unverified_populated:
        raw_feedback = project_data.get("client_feedback")
        is_quote_pending = isinstance(raw_feedback, str) and "pending" in raw_feedback.lower()
        if not is_quote_pending:
            # All fields confirmed and no pending quote marker needed; strip all [CONFIRM] tags
            content = re.sub(r"\s*\[CONFIRM[^\]]*\]", "", content)
        else:
            # Quote explicitly marked pending; keep '[CONFIRM with client]' only
            def _keep_pending_quote(match: re.Match) -> str:
                txt = match.group(0)
                if "with client" in txt.lower():
                    return txt
                return ""
            content = re.sub(r"\s*\[CONFIRM[^\]]*\]", _keep_pending_quote, content)

    return content

def _strip_code_fences(content: str) -> str:
    """Strip any Markdown/code-block fences the LLM may wrap around its output.

    Handles patterns such as:
        ```markdown\\n...\\n```
        ```md\\n...\\n```
        ```\\n...\\n```
    The LLM occasionally wraps its entire Markdown response in a fenced block,
    which causes ReactMarkdown to render it as a <pre> element showing raw text
    instead of formatted HTML.
    """
    content = content.strip()
    for lang in ("markdown", "md", ""):
        fence_open = f"```{lang}"
        if content.startswith(fence_open):
            # Remove the opening fence line
            content = content[len(fence_open):].lstrip("\n")
            # Remove the closing fence if present
            if content.endswith("```"):
                content = content[:-3].rstrip()
            return content.strip()
    return content


def _format_project_facts(project_data: dict) -> str:
    """Format non-null project fields with evidence status markers."""
    fields = {
        k: v
        for k, v in project_data.items()
        if not k.startswith("_") and v is not None
    }
    evidence = project_data.get("_evidence", {})
    fact_lines = []
    for field, value in fields.items():
        ev = evidence.get(field, "unverified")
        marker = " [CONFIRM]" if ev == "unverified" and field not in OPTIONAL_TOPICS else ""
        fact_lines.append(f"- {field.replace('_', ' ').title()}: {value}{marker}")
    return "\n".join(fact_lines)


async def _verify_and_ground_draft(
    content: str,
    project_data: dict,
    seo_metadata: dict,
) -> str:
    """Post-generation grounding and compliance pass.

    Compares the generated draft strictly against Project Data and deterministic checks,
    removing unsupported claims/embellishments, fixing banned words/US spelling, and
    restoring omitted metrics without altering structure or SEO placements.
    """
    if not content or not content.strip():
        return content

    facts = _format_project_facts(project_data)
    det_issues = collect_deterministic_grounding_issues(content, project_data=project_data)
    det_section = (
        "\nDeterministic Issues Detected (must fix in corrected_content):\n"
        + "\n".join(f"- {iss}" for iss in det_issues)
        if det_issues
        else ""
    )

    primary_kw = (seo_metadata.get("primary_keyword") or "").strip()
    sec_kws = seo_metadata.get("secondary_keywords") or []

    schema = """
{
  "status": "pass | fixed",
  "unsupported_claims": ["exact unsupported claim or embellishment found"],
  "omitted_metrics": ["exact metric or caveat from Project Data that was omitted"],
  "corrected_content": "full corrected Markdown draft if status is 'fixed', otherwise empty string"
}
"""

    prompt = f"""You are a strict fact-checking editor verifying an unpublished Jaarvis Technologies B2B case study draft against the source Project Data.

Source Project Data (ONLY approved facts):
{facts}
{det_section}

SEO Elements to Preserve:
- Primary keyword: {primary_kw or 'none'}
- Secondary keywords: {', '.join(sec_kws) if sec_kws else 'none'}

Draft to Audit:
\"\"\"
{content}
\"\"\"

Audit Rules:
1. Check every factual claim, adjective, technology, metric, timeline, delivery claim, and consequence against Source Project Data.
2. Flag and REMOVE or soften any unstated embellishments (e.g. unstated security claims like 'Secure', unstated architecture like 'external databases', invented methodologies like 'single accountable team' or 'from initial discovery through to production', unstated causes like 'as customer demand grew', or invented At-a-Glance Engagement Model/Timeline values when not in Project Data).
3. If Tech Stack is absent/None in Project Data, ensure At-a-Glance 'Tech Stack & Tools' says 'Not specified' rather than treating illustrative supporting notes as confirmed tech stack.
4. Restore any quantitative metrics or clarification caveats from Results Quantitative that were omitted (e.g. missing percentages or ROI figures).
5. Replace any banned buzzwords (cutting-edge, seamless, seamlessly, revolutionary, game-changing, robust, one-stop shop) with plain language, and fix any US spelling to Australian English.
6. Preserve all Markdown headings (# H1, ## H2), primary/secondary keywords, natural internal links, and the ## At-a-Glance table structure.
7. If the draft is already fully grounded and has no deterministic issues, return status="pass" and corrected_content=""."""

    try:
        res = await llm_client.structured_extraction(
            prompt=prompt,
            schema_description=schema,
            temperature=0.0,
            max_tokens=6000,
        )
    except Exception as exc:
        logger.warning("Post-generation grounding pass failed; keeping generated draft: %s", exc)
        return content

    if not isinstance(res, dict):
        return content

    corrected = res.get("corrected_content")
    if (
        isinstance(corrected, str)
        and corrected.strip()
        and res.get("status", "").lower() != "pass"
    ):
        cleaned = _strip_code_fences(corrected)
        # Guard against truncated/corrupted rewrites replacing a valid draft
        if len(cleaned) >= max(200, int(len(content) * 0.45)) and "#" in cleaned:
            return cleaned

    return content


def _build_generation_prompt(
    project_data: dict,
    seo_metadata: dict,
    custom_template: Optional[str] = None,
) -> str:
    """Build a focused, low-bloat generation system suffix."""
    facts = _format_project_facts(project_data)

    has_discovery_advice = (
        project_data.get("discovery_advice") is not None
        and project_data.get("discovery_advice") not in {"__declined__", "none", "n/a"}
    )

    discovery_instruction = (
        "INCLUDE the 'Honest Advice' section — discovery advice data is available."
        if has_discovery_advice
        else "OMIT the 'Honest Advice' section — no discovery advice was provided."
    )

    raw_feedback = project_data.get("client_feedback")
    is_quote_pending = isinstance(raw_feedback, str) and "pending" in raw_feedback.lower()
    has_testimonial = (
        raw_feedback is not None
        and not is_quote_pending
        and str(raw_feedback).strip().lower() not in {"__declined__", "none", "n/a", "no", "not provided", "not available"}
    )

    if has_testimonial:
        testimonial_instruction = "INCLUDE the client testimonial/quote from the data."
    elif is_quote_pending:
        testimonial_instruction = "OMIT any fabricated quote. Include: 'Client quote pending review [CONFIRM with client].'"
    else:
        testimonial_instruction = (
            "OMIT the Client Perspective / testimonial section entirely — no client quote was provided. "
            "Do NOT invent a quote and do NOT insert a '[CONFIRM with client]' placeholder."
        )

    has_consequences = (
        project_data.get("operational_consequences") is not None
        and str(project_data.get("operational_consequences")).strip().lower() not in {"__declined__", "none", "n/a", "no"}
    )

    consequences_instruction = (
        "INCLUDE the stated operational/commercial consequences in The Challenge."
        if has_consequences
        else "OMIT any speculative commercial or growth consequences in The Challenge — operational consequences were not provided."
    )

    has_quantitative_results = (
        project_data.get("results_quantitative") is not None
        and project_data.get("results_quantitative") not in {"__declined__", "none", "n/a"}
    )

    results_instruction = (
        "INCLUDE verified numerical results from Project Data. State numbers and percentages accurately."
        if has_quantitative_results
        else "OMIT numerical metrics or percentages. Present ONLY the verified qualitative outcomes. NEVER invent numbers, percentages, or turnaround time deltas (e.g. do NOT fabricate 'from hours to minutes' or arbitrary percentage gains)."
    )

    template_instruction = (
        f"""Follow this custom case study blueprint provided by the user:
```
{custom_template.strip()}
```
Map the collected project data accurately into the sections and structure requested by the custom blueprint above."""
        if custom_template and custom_template.strip()
        else "Follow the Jaarvis case study template exactly."
    )

    primary_kw = (seo_metadata.get("primary_keyword") or "").strip()
    primary_kw_instruction = (
        f"- Primary keyword '{primary_kw}' placement and frequency:\n"
        f"  - Include '{primary_kw}' naturally in the single top-level # H1 heading.\n"
        f"  - Include '{primary_kw}' in the very first narrative sentence of the Executive Summary (before any table or callout).\n"
        f"  - Include '{primary_kw}' in at least one ## H2 subheading where natural (e.g. '## The Solution: ...').\n"
        f"  - Target 3–4 total natural occurrences across the narrative body (never repeat mechanically or engage in keyword stuffing)."
        if primary_kw
        else ""
    )

    sec_kws = seo_metadata.get("secondary_keywords") or []
    sec_kw_display = ", ".join(sec_kws) if sec_kws else "none specified"
    sec_kw_instruction = (
        f"- Secondary keywords: {sec_kw_display}\n"
        f"  - Naturally incorporate 2–3 of these secondary keywords into relevant Challenge, Solution, or Architecture sections ONLY where factually supported by Project Data (never force unrelated keywords or fabricate capabilities)."
        if sec_kws
        else ""
    )

    return f"""
You are generating a complete, publication-ready case study for Jaarvis Technologies.
{template_instruction}

## Project Data
{facts}

## SEO Configuration
- Primary keyword: {seo_metadata.get('primary_keyword', 'not specified')}
- Secondary keywords: {sec_kw_display}
- Title tag: {seo_metadata.get('title_tag', '')}
- Meta description: {seo_metadata.get('meta_description', '')}
- URL slug: {seo_metadata.get('url_slug', '')}
- Internal links to include: {json.dumps(seo_metadata.get('internal_links', []))}

## Section Instructions
{discovery_instruction}
{consequences_instruction}
{testimonial_instruction}
{results_instruction}

## Writing, Brand & SEO Rules
- Ground all facts strictly in Project Data; omit any section whose data is absent.
- Use Australian English, numerals for statistics, and a formal, calm, plain-spoken tone (no hype buzzwords).
- Preserve `[CONFIRM]` tags only on items marked `[CONFIRM]` in Project Data (or explicitly pending client feedback).
{primary_kw_instruction}
{sec_kw_instruction}
- Use primary and secondary keywords naturally in plain prose — NEVER bold keywords (**...**) just to highlight them.
- Embed internal links naturally inside narrative sentences (such as in The Solution & Delivery) — NEVER place links inside parentheses and NEVER place links inside the ## At-a-Glance table.
- Target 600–1,200 words (never invent details to inflate word count), using `# H1`, `## H2`, `### H3`, and a Next Steps CTA at the end.

## Output Format
Generate the full case study using Markdown headings and body text, starting directly with the # H1 heading followed immediately by ## Executive Summary.
Do NOT wrap your response in a code block or any ``` fencing — output the Markdown directly.
Do not include the SEO metadata block in the main content — that is separate.
{"Place ## At-a-Glance as a Markdown table at the end after ## Next Steps using the sidebar dimensions. Use the exact Client descriptor from Project Data, and ONLY include Engagement Model or Timeline rows if explicitly stated in Project Data (otherwise omit those rows or write 'Not specified')." if not custom_template else ""}
"""


def _parse_sections(content: str) -> dict:
    """Extract named sections from the Markdown content."""
    import re

    sections: dict[str, str] = {}
    # Split on H2 headings
    parts = re.split(r"^## (.+)$", content, flags=re.MULTILINE)

    if parts:
        sections["intro"] = parts[0].strip()

    for i in range(1, len(parts) - 1, 2):
        heading = parts[i].strip().lower().replace(" ", "_")
        body = parts[i + 1].strip() if i + 1 < len(parts) else ""
        sections[heading] = body

    return sections


def _generate_image_briefs(project_data: dict, primary_kw: Optional[str] = None) -> list[dict]:
    """Generate image brief recommendations based on project context."""
    briefs = []
    client = project_data.get("client_name") or "the client"
    industry = project_data.get("client_industry") or "business"
    solution = project_data.get("solution_description") or "custom software solution"
    kw_label = primary_kw or solution

    # Hero image brief
    hero_alt = f"Team at {client} collaborating on {kw_label} engineered by Jaarvis Technologies."
    briefs.append({
        "type": "hero_image",
        "title": "Editorial Hero Image",
        "art_direction": (
            f"Documentary-style photography of an Australian {industry} workplace. "
            "Natural lighting, clean composition, 16:9 aspect ratio. "
            "No holographic overlays, glowing circuits, or artificial neon."
        ),
        "alt_text": hero_alt[:120],
        "placement": "Page header / Open Graph image",
        "note": "Illustrative / Concept — replace with actual client photography if available.",
    })

    # Always ensure a secondary architecture / workflow diagram brief is included
    tech = project_data.get("tech_stack") or "AWS cloud infrastructure and modern APIs"
    diag_alt = f"Architecture workflow diagram for {kw_label} deployed at {client}."
    briefs.append({
        "type": "architecture_diagram",
        "title": f"{kw_label[:40]} — Architecture Overview",
        "description": (
            f"System flow diagram showing the components of the solution "
            f"built for {client}. Include: {tech}."
        ),
        "format": "Mermaid flowchart or structured diagram",
        "alt_text": diag_alt[:120],
        "placement": "Within the Solution & Delivery section",
        "note": "Illustrative / Concept",
    })

    return briefs
