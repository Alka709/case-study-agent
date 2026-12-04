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
from app.services.seo.seo_service import generate_seo_metadata_smart
from app.services.validation import (
    classify_input_depth,
    collect_deterministic_grounding_issues,
    validate_case_study,
)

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
    # Build SEO metadata (LLM-crafted with deterministic length/keyword guard & fallback)
    seo_metadata = await generate_seo_metadata_smart(project_data, seo_config)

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
) -> dict:
    """Apply user revision instructions to an existing draft.

    Does not restart the interview — works on the existing content only.
    """
    seo_metadata = await generate_seo_metadata_smart(project_data, seo_config)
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
    content = await _verify_and_ground_draft(
        content,
        project_data,
        seo_metadata,
        revision_instructions=revision_instructions,
    )

    # Ensure [CONFIRM] markers are removed for user-confirmed fields
    content = _clean_confirmed_markers(content, project_data)

    sections = _parse_sections(content)
    draft = {"content": content, "sections": sections}
    validation = validate_case_study(draft, seo_metadata, project_data=project_data)

    return {
        "content": content,
        "sections": sections,
        "seo_metadata": seo_metadata,
        "image_briefs": existing_briefs
        if existing_briefs is not None
        else _generate_image_briefs(project_data, primary_kw=seo_metadata.get("primary_keyword")),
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
    revision_instructions: Optional[str] = None,
) -> str:
    """Two-step post-generation fact-check critic and plain-Markdown repair pass.

    1. Critic (`structured_extraction`, compact JSON): checks claims, numbers, entities,
       missing metrics, and missing target keywords against Project Data (plus approved
       revision instructions when revising).
    2. Repair (`chat_completion`, direct Markdown): runs ONLY when the critic or
       deterministic validator flags issues, avoiding fragile Markdown-inside-JSON parsing.
    """
    if not content or not content.strip():
        return content

    facts = _format_project_facts(project_data)
    det_issues = collect_deterministic_grounding_issues(
        content,
        project_data=project_data,
        seo_metadata=seo_metadata,
    )
    det_section = (
        "\nDeterministic Issues Detected:\n" + "\n".join(f"- {iss}" for iss in det_issues)
        if det_issues
        else ""
    )

    revision_section = (
        f"\nApproved Revision Instructions (edits requested directly by the user are approved):\n{revision_instructions}\n"
        if revision_instructions and revision_instructions.strip()
        else ""
    )

    primary_kw = (seo_metadata.get("primary_keyword") or "").strip()
    sec_kws = seo_metadata.get("secondary_keywords") or []

    critic_schema = """
{
  "status": "pass | fail",
  "unsupported_claims": ["exact unstated client claim, invented metric, timeline, client tech, or ungrounded consequence"],
  "omitted_metrics": ["exact metric or caveat from Project Data that was omitted"],
  "keyword_gaps": ["missing clean primary or secondary keyword that factually fits Project Data"],
  "brand_issues": ["banned hype words or US spelling issues"]
}
"""

    critic_prompt = f"""You are a strict fact-checking critic comparing an unpublished Jaarvis Technologies case study draft against Source Project Data.

Source Project Data (ONLY approved client facts):
{facts}
{revision_section}{det_section}

Target SEO Keywords:
- Primary keyword: {primary_kw or 'none'}
- Secondary keywords: {', '.join(sec_kws) if sec_kws else 'none'}

Draft to Audit:
\"\"\"
{content}
\"\"\"

Audit Rules:
1. Check every client-specific claim, number, metric, timeline, industry label, technology, quote attribution, rejected alternative, and consequence against Source Project Data (and Approved Revision Instructions, if present).
2. Brief general industry background or verified Jaarvis methodology (problem-first scoping, vendor-neutral build, single accountable team) is acceptable ONLY if clearly framed as general context and NOT attributed as an unstated client event/system/metric, and does NOT mention discovery advice when Discovery Advice is absent/None.
3. NEVER allow invented quote speaker names/titles (e.g. "Support Operations Lead") not explicitly present in Client Feedback, and NEVER allow invented comparisons to rejected alternatives (e.g. "rather than pre-scripted chatbots" or "off-the-shelf tools") when Alternatives Considered is absent/None.
4. If Tech Stack is absent/None in Project Data, At-a-Glance 'Tech Stack & Tools' must say 'Not specified'. If Client Industry is absent/None, do not invent an unstated sub-sector beyond what Project Data supports.
5. Unless Approved Revision Instructions asked to remove metrics, flag quantitative metrics from Results Quantitative that were omitted.
6. Flag any target primary/secondary keywords missing from prose or subheadings when factually supported by Project Data.
7. Return status="pass" with empty lists if everything is grounded and clean; otherwise return status="fail" with specific items."""

    try:
        critic = await llm_client.structured_extraction(
            prompt=critic_prompt,
            schema_description=critic_schema,
            temperature=0.0,
            max_tokens=1500,
        )
    except Exception as exc:
        logger.warning("Post-generation fact-check critic failed; keeping draft: %s", exc)
        critic = {}

    unsupported = critic.get("unsupported_claims") or [] if isinstance(critic, dict) else []
    omitted = critic.get("omitted_metrics") or [] if isinstance(critic, dict) else []
    kw_gaps = critic.get("keyword_gaps") or [] if isinstance(critic, dict) else []
    brand_issues = critic.get("brand_issues") or [] if isinstance(critic, dict) else []
    critic_status = str(critic.get("status", "")).lower() if isinstance(critic, dict) else ""

    needs_repair = (
        critic_status in {"fail", "fixed"}
        or bool(unsupported or omitted or kw_gaps or brand_issues or det_issues)
    )
    if not needs_repair:
        return content

    issues_lines: list[str] = []
    if unsupported:
        issues_lines.append("Unsupported client claims to remove or soften:\n" + "\n".join(f"- {x}" for x in unsupported))
    if omitted:
        issues_lines.append("Omitted Project Data metrics/caveats to restore accurately:\n" + "\n".join(f"- {x}" for x in omitted))
    if kw_gaps:
        issues_lines.append("Missing target keywords to weave naturally into prose or a relevant ## H2/### H3 heading (plain text, never bolded):\n" + "\n".join(f"- {x}" for x in kw_gaps))
    if brand_issues or det_issues:
        all_brand = list(dict.fromkeys([*brand_issues, *det_issues]))
        issues_lines.append("Deterministic / brand / Australian English issues to fix:\n" + "\n".join(f"- {x}" for x in all_brand))

    repair_suffix = f"""
You are a strict fact-checking editor repairing a Jaarvis Technologies case study draft.
Apply ONLY the fixes listed below while preserving valid sections, headings, internal links, and the ## At-a-Glance table.
Do NOT invent new client facts, numbers, timelines, or technologies. Keep keywords as plain prose (NEVER bold **...**).
Return ONLY the full corrected Markdown directly — no preamble, no explanation, and no ``` code fences.

Source Project Data:
{facts}
{revision_section}
Fixes Required:
{chr(10).join(issues_lines)}
"""

    try:
        repaired = await chat_completion(
            messages=[{"role": "user", "content": f"Draft to repair:\n\n{content}"}],
            system_suffix=repair_suffix,
            temperature=0.0,
            max_tokens=6000,
            prompt_mode="draft",
        )
    except Exception as exc:
        logger.warning("Post-generation repair pass failed; keeping original draft: %s", exc)
        return content

    cleaned = _strip_code_fences(repaired or "")
    # Guard against empty/truncated rewrites replacing a valid draft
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
        testimonial_instruction = (
            "INCLUDE the client testimonial/quote from the data verbatim. "
            "Include a speaker name, title, or company attribution ONLY if explicitly provided in Client Feedback; "
            "otherwise omit the attribution line (NEVER invent a speaker title or role)."
        )
    elif is_quote_pending:
        testimonial_instruction = "OMIT any fabricated quote. Include: 'Client quote pending review [CONFIRM with client].'"
    else:
        testimonial_instruction = (
            "OMIT the Client Perspective / testimonial section entirely — no client quote was provided. "
            "Do NOT invent a quote and do NOT insert a '[CONFIRM with client]' placeholder."
        )

    has_alternatives = (
        project_data.get("alternatives_considered") is not None
        and str(project_data.get("alternatives_considered")).strip().lower() not in {"__declined__", "none", "n/a", "no"}
    )

    alternatives_instruction = (
        "INCLUDE the stated alternatives considered and rationale in The Solution & Delivery."
        if has_alternatives
        else "OMIT any comparison against rejected alternatives or other tools (e.g. do NOT invent phrases like 'rather than pre-scripted chatbots' or 'off-the-shelf products') — alternatives were not provided."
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
        f"  - Naturally weave EACH listed secondary keyword into relevant body paragraphs (Challenge, Solution, Architecture, or Results) AND integrate at least one secondary keyword naturally into a ## H2 or ### H3 subheading where factually supported by Project Data (never force unrelated keywords or fabricate capabilities)."
        if sec_kws
        else ""
    )

    input_depth = classify_input_depth(project_data)
    if input_depth == "rich":
        depth_instruction = (
            "- Input Depth: RICH — target 800–1,200 words using comprehensive workflow, architecture, and verified metric details from Project Data."
        )
    else:
        depth_instruction = (
            "- Input Depth: SPARSE — target a crisp, high-signal 400–600 words cleanly structured for long-tail search. NEVER invent client metrics, systems, timelines, or outcomes to pad length. To add legitimate depth where client facts are concise, you may include brief **general industry context** (clearly framed as general sector reality, never attributed to the client's specific unstated processes/losses) and **verified Jaarvis delivery principles** from Brand Context (problem-first scoping, vendor-neutral engineering, single accountable team — omit discovery-phase references if Discovery Advice is absent/declined)."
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
{alternatives_instruction}
{consequences_instruction}
{testimonial_instruction}
{results_instruction}

## Writing, Brand & SEO Rules
- Ground all client-specific facts strictly in Project Data; omit any section whose data is absent.
- Use Australian English, numerals for statistics, and a formal, calm, plain-spoken tone (no hype buzzwords).
- Preserve `[CONFIRM]` tags only on items marked `[CONFIRM]` in Project Data (or explicitly pending client feedback).
{primary_kw_instruction}
{sec_kw_instruction}
- Use primary and secondary keywords naturally in plain prose — NEVER bold keywords (**...**) just to highlight them.
- Embed internal links naturally inside narrative sentences (such as in The Solution & Delivery) — NEVER place links inside parentheses and NEVER place links inside the ## At-a-Glance table.
{depth_instruction} Using `# H1`, `## H2`, `### H3`, and a Next Steps CTA at the end.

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
