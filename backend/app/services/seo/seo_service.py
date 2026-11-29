"""SEO service — keyword suggestions, metadata generation, audit application.

SEO is modular and clearly separates:
  - User-provided keywords (highest trust)
  - LLM-suggested keywords (labelled as suggestions)
  - Keyword Planner API keywords (labelled as researched)

Never fabricates search volume, CPC, or difficulty.
"""

from __future__ import annotations

import json
import logging
import re
from typing import Optional

import httpx

from app.core.config import get_settings
from app.services.llm_client import structured_extraction

logger = logging.getLogger(__name__)

# Jaarvis hero service internal link map
SERVICE_LINKS: dict[str, str] = {
    "custom software": "/our-services/custom-software-development/",
    "custom software development": "/our-services/custom-software-development/",
    "ai": "/our-services/ai-solutions/",
    "ai solutions": "/our-services/ai-solutions/",
    "erp": "/our-services/erp-crm/",
    "crm": "/our-services/erp-crm/",
    "erp crm": "/our-services/erp-crm/",
    "it consulting": "/our-services/it-consulting/",
    "managed services": "/our-services/it-managed-services/",
    "dedicated teams": "/our-services/dedicated-teams/",
}


async def suggest_keywords(
    project_data: dict,
    seo_config: dict,
) -> dict:
    """Generate LLM-based keyword suggestions.

    Does not fabricate volumes or difficulty scores.
    Returns suggestions labelled clearly as 'suggested' (not researched).
    """
    industry = project_data.get("client_industry", "")
    solution = project_data.get("solution_description", "")
    challenge = project_data.get("business_challenge", "")
    tech_stack = project_data.get("tech_stack", "")
    existing_primary = seo_config.get("primary_keyword", "")

    schema = """
{
  "primary_keyword": "best primary keyword for this case study (commercial intent)",
  "secondary_keywords": ["keyword 2", "keyword 3"],
  "lsi_keywords": ["related term 1", "related term 2", "related term 3"],
  "rationale": "one sentence explaining the keyword choices"
}
"""

    prompt = f"""Project context:
Industry: {industry}
Solution: {solution}
Challenge: {challenge}
Tech stack: {tech_stack}
User-specified primary keyword (if any): {existing_primary}

Jaarvis hero services: Custom Software Development, ERP/CRM, AI Solutions, Dedicated Teams, IT Consulting.

Suggest SEO keywords for a Jaarvis case study targeting this project.
Focus on commercial/transactional intent keywords relevant to Australian B2B technology services.
Examples of good keywords: 'custom software development melbourne', 'erp implementation australia',
'ai knowledge assistant', 'logistics software development'.

Do not include search volumes, CPC or difficulty scores."""

    result = await structured_extraction(prompt, schema)
    result["source"] = "suggested"
    result["note"] = (
        "These keywords are LLM suggestions based on project context. "
        "They have not been validated against search volume data."
    )
    return result


async def fetch_keyword_planner_data(keywords: list[str]) -> dict:
    """Attempt to fetch keyword data from the Keyword Planner API.

    Returns an empty dict with an error message if the API is unavailable.
    """
    settings = get_settings()
    base_url = settings.keyword_planner_url

    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            response = await client.post(
                f"{base_url}/api/v1/keywords/discover",
                json={"seed_keywords": keywords, "limit": 20},
            )
            response.raise_for_status()
            return {"source": "keyword_planner", "data": response.json()}
    except (httpx.ConnectError, httpx.TimeoutException):
        return {
            "source": "keyword_planner",
            "data": None,
            "error": "Keyword Planner API is not available. Using LLM suggestions only.",
        }
    except Exception as exc:
        logger.warning("Keyword Planner API error: %s", exc)
        return {
            "source": "keyword_planner",
            "data": None,
            "error": str(exc),
        }


def generate_seo_metadata(
    project_data: dict,
    seo_config: dict,
) -> dict:
    """Generate SEO metadata deterministically where possible.

    Returns title tag, meta description, URL slug, heading structure,
    internal links, and schema markup.
    """
    primary_kw = (seo_config.get("primary_keyword") or "").strip()
    if not primary_kw and project_data.get("seo_keywords"):
        raw_keywords = project_data["seo_keywords"]
        if raw_keywords and raw_keywords not in {"__declined__", "none", "n/a"}:
            # Pick the user's first/leading keyword (split on comma or semicolon)
            split_kws = re.split(r"[,;]", raw_keywords)
            first_kw = split_kws[0].strip().strip("\"'").strip()
            if first_kw:
                primary_kw = first_kw
    client = project_data.get("client_name") or "Client"
    industry = project_data.get("client_industry", "")
    solution = project_data.get("solution_description", "")[:60] if project_data.get("solution_description") else ""
    result_highlight = ""
    if project_data.get("results_quantitative"):
        result_highlight = project_data["results_quantitative"][:50]

    # Title tag: 50–65 chars
    # Priority: primary_keyword → project_name → client_name → generic fallback
    project_name = project_data.get("project_name") or ""
    if primary_kw:
        if client and client != "Client":
            candidate = f"{primary_kw.title()} for {client} | Jaarvis Case Study"
        else:
            candidate = f"{primary_kw.title()} Case Study | Jaarvis Technologies"
        if 50 <= len(candidate) <= 65:
            title_base = candidate
        elif len(candidate) < 50:
            title_base = f"{primary_kw.title()}: Enterprise Delivery | Jaarvis Case Study"
        else:
            title_base = f"{primary_kw.title()} | Jaarvis Case Study"
    elif project_name:
        candidate = f"{project_name.title()} | Jaarvis Technologies Case Study"
        title_base = candidate if 50 <= len(candidate) <= 65 else f"{project_name.title()} | Jaarvis Case Study"
    elif client and client != "Client":
        candidate = f"{client} Software Transformation | Jaarvis Case Study"
        title_base = candidate if 50 <= len(candidate) <= 65 else f"{client} | Jaarvis Case Study"
    else:
        title_base = "Custom Software Delivery & Transformation | Jaarvis Case Study"
    title_tag = title_base[:65]

    # Meta description: 130–155 chars, outcome-driven, keyword-rich
    if primary_kw and primary_kw.lower() not in (result_highlight or "").lower():
        if result_highlight:
            meta_desc = f"How Jaarvis Technologies delivered {primary_kw.lower()} for {client}, delivering {result_highlight} with honest, vendor-neutral advice."
        else:
            meta_desc = f"How Jaarvis Technologies delivered {primary_kw.lower()} for {client} to solve {industry} operational bottlenecks with vendor-neutral advice."
    elif result_highlight:
        meta_desc = f"How Jaarvis Technologies helped {client} {result_highlight}. Honest advice, vendor-neutral delivery."
    else:
        meta_desc = f"How Jaarvis Technologies helped {client} solve {industry} challenges through custom software delivery."

    if len(meta_desc) < 130:
        meta_desc = meta_desc.rstrip(".") + ". Read the verified Australian case study."
    meta_desc = meta_desc[:155]

    # URL slug
    slug_base = primary_kw or (f"{client}-{industry}").lower()
    slug = re.sub(r"[^a-z0-9]+", "-", slug_base.lower()).strip("-")
    url_slug = f"/case-study/{slug}/"

    # Internal links — match solution and tech stack to service pages
    internal_links = _suggest_internal_links(project_data)

    # Schema markup
    schema = _generate_schema(title_tag, meta_desc, primary_kw)

    return {
        "title_tag": title_tag,
        "meta_description": meta_desc,
        "url_slug": url_slug,
        "primary_keyword": primary_kw,
        "h1": f"Case Study: {title_base.replace(' | Jaarvis Case Study', '')}",
        "internal_links": internal_links,
        "canonical_url": f"https://jaarvis.com.au{url_slug}",
        "schema_markup": schema,
        "char_count": {
            "title": len(title_tag),
            "meta": len(meta_desc),
        },
    }


def apply_audit_recommendations(
    seo_metadata: dict,
    audit_issues: dict,
) -> dict:
    """Apply relevant SEO audit recommendations to the case study metadata.

    Returns enriched metadata with audit notes attached.
    Only case-study-relevant issues are applied.
    """
    notes = []
    site_wide = audit_issues.get("site_wide", [])

    for issue in site_wide:
        lower = issue.lower()
        if "title" in lower and len(seo_metadata.get("title_tag", "")) > 65:
            notes.append("Title tag exceeds 65 characters — shorten it.")
        if "description" in lower and len(seo_metadata.get("meta_description", "")) > 155:
            notes.append("Meta description exceeds 155 characters — trim it.")
        if "canonical" in lower:
            notes.append(f"Set canonical URL to {seo_metadata.get('canonical_url', '')}.")

    seo_metadata["audit_notes"] = notes
    return seo_metadata


def _suggest_internal_links(project_data: dict) -> list[dict]:
    """Suggest internal links based on the solution and tech stack."""
    text = " ".join([
        (project_data.get("solution_description") or ""),
        (project_data.get("tech_stack") or ""),
        (project_data.get("key_functionalities") or ""),
    ]).lower()

    links = []
    seen_paths = set()
    for keyword, path in SERVICE_LINKS.items():
        if keyword in text and path not in seen_paths:
            links.append({"anchor": keyword.title(), "path": path, "url": f"https://jaarvis.com.au{path}"})
            seen_paths.add(path)

    # Always include at least one relevant service link
    if not links:
        links.append({
            "anchor": "Custom Software Development",
            "path": "/our-services/custom-software-development/",
            "url": "https://jaarvis.com.au/our-services/custom-software-development/",
        })

    return links[:4]  # Cap at 4 as per SEO guidelines


def _generate_schema(title: str, description: str, keyword: str) -> dict:
    return {
        "@context": "https://schema.org",
        "@type": "TechArticle",
        "headline": title,
        "description": description,
        "author": {
            "@type": "Organization",
            "name": "Jaarvis Technologies",
            "url": "https://jaarvis.com.au",
        },
        "publisher": {
            "@type": "Organization",
            "name": "Jaarvis Technologies",
            "logo": {
                "@type": "ImageObject",
                "url": "https://jaarvis.com.au/assets/logo.png",
            },
        },
        "about": [
            {"@type": "Thing", "name": keyword or "Custom Software Development"}
        ],
    }
