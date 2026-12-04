"""SEO service — keyword suggestions, metadata generation, audit application.

SEO is modular and clearly separates:
  - User-provided keywords (highest trust)
  - LLM-suggested keywords (labelled as suggestions)
  - Keyword Planner API keywords (labelled as researched)

Never fabricates search volume, CPC, or difficulty.
"""

from __future__ import annotations

import ast
import json
import logging
import re
from typing import Any, Optional

import httpx

from app.core.config import get_settings
from app.services import llm_client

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

_SERVICE_ANCHORS: dict[str, str] = {
    "/our-services/custom-software-development/": "custom software development",
    "/our-services/ai-solutions/": "AI solutions",
    "/our-services/erp-crm/": "ERP and CRM systems",
    "/our-services/it-consulting/": "IT consulting services",
    "/our-services/it-managed-services/": "managed IT services",
    "/our-services/dedicated-teams/": "dedicated engineering teams",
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

    result = await llm_client.structured_extraction(prompt, schema)
    if result.get("primary_keyword"):
        result["primary_keyword"] = _clean_str(result["primary_keyword"])
    if result.get("secondary_keywords"):
        result["secondary_keywords"] = _clean_keyword_list(result["secondary_keywords"])
    if result.get("lsi_keywords"):
        result["lsi_keywords"] = _clean_keyword_list(result["lsi_keywords"])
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


# ---------------------------------------------------------------------------
# Clean string & formatting helpers for SEO metadata
# ---------------------------------------------------------------------------

def _clean_str(val: Any) -> str:
    """Clean any value to a pure human-readable string without array or quotation formatting."""
    if val is None:
        return ""
    if isinstance(val, (list, tuple, set)):
        for item in val:
            cleaned = _clean_str(item)
            if cleaned:
                return cleaned
        return ""
    s = str(val).strip()
    if not s:
        return ""
    # Check if string is a Python or JSON list/tuple representation e.g. "['AI tender...', '...']"
    if (s.startswith("[") and s.endswith("]")) or (s.startswith("(") and s.endswith(")")):
        try:
            parsed = ast.literal_eval(s)
            if isinstance(parsed, (list, tuple, set)) and parsed:
                return _clean_str(list(parsed)[0])
        except Exception:
            try:
                parsed = json.loads(s)
                if isinstance(parsed, (list, tuple, set)) and parsed:
                    return _clean_str(list(parsed)[0])
            except Exception:
                pass
    # Strip any stray leading/trailing brackets, braces, quotes, backticks
    s = re.sub(r"^[\[\(\{\'\"\`\s]+", "", s)
    s = re.sub(r"[\]\)\}\'\"\`\s]+$", "", s)
    # Strip trailing punctuation like periods or commas
    s = re.sub(r"[\.,;:_]+$", "", s).strip()
    # Normalize multiple whitespaces
    s = re.sub(r"\s+", " ", s)
    return s


def _clean_keyword_list(val: Any) -> list[str]:
    """Parse and clean a list or delimited string of keywords into clean strings."""
    if not val:
        return []
    if isinstance(val, str) and val.strip().lower() in {"__declined__", "none", "n/a", "[]"}:
        return []
    items: list[Any] = []
    if isinstance(val, (list, tuple, set)):
        items = list(val)
    elif isinstance(val, str):
        s = val.strip()
        if (s.startswith("[") and s.endswith("]")) or (s.startswith("(") and s.endswith(")")):
            try:
                parsed = ast.literal_eval(s)
                if isinstance(parsed, (list, tuple, set)):
                    items = list(parsed)
            except Exception:
                try:
                    parsed = json.loads(s)
                    if isinstance(parsed, (list, tuple, set)):
                        items = list(parsed)
                except Exception:
                    pass
        if not items:
            items = re.split(r"[,;\n]", s)
    cleaned = []
    for item in items:
        c = _clean_str(item)
        c = re.sub(r"^(?:and|or)\s+", "", c, flags=re.IGNORECASE).strip()
        if c and c.lower() not in {"__declined__", "none", "n/a"} and c not in cleaned:
            cleaned.append(c)
    return cleaned


def _truncate_at_word_boundary(text: str, max_len: int) -> str:
    """Ensure text does not exceed max_len without cutting a word in half."""
    text = text.strip()
    if len(text) <= max_len:
        return text
    cut = text[:max_len]
    last_space = cut.rfind(" ")
    if last_space > 0:
        res = cut[:last_space].rstrip(" ,;:-_")
    else:
        res = cut.rstrip(" ,;:-_")
    # Clean dangling conjunctions/prepositions at the end
    res = re.sub(r"\b(and|or|with|for|the|of|in|to|a|an)\s*$", "", res, flags=re.IGNORECASE).rstrip(" ,;:-_")
    return res


_ACRONYMS = {
    "ai", "saas", "erp", "crm", "api", "apis", "rag", "ml", "bi", "it",
    "aws", "sql", "b2b", "ui", "ux", "roi", "llm", "nlp", "mvp", "cto", "cio",
}

_META_OUTCOME_VERBS = (
    "helped", "delivered", "reduced", "improved", "automated",
    "built", "optimised", "engineered", "achieved",
)


def _smart_title_case(text: str) -> str:
    """Title-case text while preserving common uppercase technical acronyms (AI, SaaS, ERP, etc.)."""
    def _cap_part(word: str) -> str:
        low = word.lower()
        if low in _ACRONYMS:
            return low[:-1].upper() + "s" if low.endswith("s") and low != "saas" and low != "aws" else ("SaaS" if low == "saas" else low.upper())
        return word[:1].upper() + word[1:] if word else ""

    out_words = []
    for token in (text or "").split():
        parts = token.split("-")
        out_words.append("-".join(_cap_part(p) for p in parts))
    return " ".join(out_words)


def _smart_kw_prose(text: str) -> str:
    """Preserve uppercase acronyms while formatting a keyword smoothly inside prose."""
    return " ".join(
        "-".join(
            ("SaaS" if p.lower() == "saas" else (p.upper() if p.lower() in _ACRONYMS else p.lower()))
            for p in tok.split("-")
        )
        for tok in (text or "").split()
    )


def _extract_clean_metric(results_str: Any, max_len: int = 55) -> str:
    """Extract a clean, self-contained outcome snippet without chopping words."""
    raw = _clean_str(results_str)
    if not raw:
        return ""
    lower = raw.lower()
    if any(neg in lower for neg in ("not available", "no verified", "none", "n/a", "__declined__", "qualitative only")):
        return ""

    clauses = re.split(r"[;\.]|\s+and\s+|,", raw)
    for c in clauses:
        c_clean = re.sub(r"^(delivering|delivered|achieved|achieving)\s+", "", c.strip(), flags=re.IGNORECASE).strip()
        if 12 <= len(c_clean) <= max_len:
            return c_clean

    if clauses and clauses[0].strip():
        first = re.sub(r"^(delivering|delivered|achieved|achieving)\s+", "", clauses[0].strip(), flags=re.IGNORECASE).strip()
        if len(first) <= max_len:
            return first

    return re.sub(
        r"^(delivering|delivered|achieved|achieving)\s+", "", _truncate_at_word_boundary(raw, max_len), flags=re.IGNORECASE
    ).strip()


def _build_seo_title(primary_kw: str, project_name: str, client: str) -> str:
    """Generate clean fallback SEO title between 50 and 65 characters."""
    kw = _clean_str(primary_kw)
    pname = _clean_str(project_name)
    cname = _clean_str(client)
    if cname.lower() in {"client", "organisation", "a client", "an organisation", "none", "n/a"}:
        cname = ""

    base_kw = _smart_title_case(kw or pname)
    if base_kw:
        candidates = []
        if cname and len(cname) <= 28:
            candidates.extend([
                f"{base_kw} for {cname} | Jaarvis Case Study",
                f"{base_kw} for {cname} | Jaarvis",
            ])
        candidates.extend([
            f"{base_kw} Case Study | Jaarvis Technologies",
            f"Custom {base_kw} Solutions | Jaarvis Case Study",
            f"{base_kw} Solutions | Jaarvis Case Study",
            f"{base_kw} | Jaarvis Case Study",
            f"{base_kw} | Jaarvis Technologies",
            f"{base_kw} | Jaarvis",
        ])
        for cand in candidates:
            if 50 <= len(cand) <= 65:
                return cand
        if len(base_kw) + len(" | Jaarvis") > 65:
            return f"{_truncate_at_word_boundary(base_kw, 65 - len(' | Jaarvis'))} | Jaarvis"
        for cand in candidates:
            if len(cand) <= 65:
                return cand
        return f"{base_kw} | Jaarvis Case Study"[:65]

    if cname:
        cand = f"{cname} Software Delivery | Jaarvis Case Study"
        if len(cand) <= 65:
            return cand
    return "Custom Software Delivery & Transformation | Jaarvis Case Study"


def _build_meta_description(
    primary_kw: str,
    client: str,
    industry: str,
    outcome: str,
    secondary_kw: str = "",
) -> str:
    """Generate clean fallback SEO meta description between 130 and 155 characters."""
    kw = _smart_kw_prose(_clean_str(primary_kw))
    sec = _smart_kw_prose(_clean_str(secondary_kw))
    cl = _clean_str(client)
    ind = _clean_str(industry)
    res = _clean_str(outcome)

    if not cl or cl.lower() in {"client", "none", "n/a", "null"}:
        cl = "an Australian organisation"
    elif cl.lower() in {"organisation", "an organisation"}:
        cl = "a leading organisation"
    elif len(cl) > 45:
        parts = re.split(r"\s+(?:with|which|that|having)\s+|,\s*", cl, maxsplit=1)
        cl = parts[0].strip() if parts and len(parts[0]) >= 15 else _truncate_at_word_boundary(cl, 42)

    if kw:
        mains = [
            *(
                [
                    f"How Jaarvis Technologies delivered {kw} for {cl} with {sec}, achieving {res}",
                    f"How Jaarvis delivered {kw} for {cl} with {sec}, achieving {res}",
                ]
                if res and sec and sec.lower() not in kw.lower() and kw.lower() not in res.lower()
                else []
            ),
            *(
                [
                    f"How Jaarvis Technologies delivered {kw} for {cl}, achieving {res}",
                    f"How Jaarvis delivered {kw} for {cl}, achieving {res}",
                ]
                if res and kw.lower() not in res.lower()
                else []
            ),
            *(
                [
                    f"How Jaarvis Technologies delivered {kw} and {sec} for {cl} to improve operations",
                    f"How Jaarvis delivered {kw} and {sec} for {cl} across {ind or 'core'} workflows",
                ]
                if sec and sec.lower() not in kw.lower()
                else []
            ),
            *(
                [f"How Jaarvis Technologies delivered {kw} for {cl} to solve {ind} bottlenecks"]
                if ind
                else []
            ),
            f"How Jaarvis Technologies delivered {kw} for {cl} through custom engineering",
            f"How Jaarvis delivered {kw} for {cl}",
        ]
    elif res:
        mains = [
            f"How Jaarvis Technologies helped {cl} achieve {res} through custom software",
            f"How Jaarvis helped {cl} achieve {res}",
        ]
    else:
        mains = [
            f"How Jaarvis Technologies helped {cl} streamline {ind or 'operational'} workflows with custom software",
            f"How Jaarvis delivered custom software solutions for {cl}",
        ]

    closers = (
        ". Read the verified Australian case study.",
        ". Read the verified case study.",
        ". Honest advice, built to last.",
        ". Read the full case study.",
        ".",
    )
    for main in mains:
        for closer in closers:
            cand = f"{main}{closer}".replace("..", ".")
            if 130 <= len(cand) <= 155:
                return cand

    for closer in closers[:-1]:
        avail = 155 - len(closer)
        for main in mains:
            cand = f"{_truncate_at_word_boundary(main, avail)}{closer}".replace("..", ".")
            if 130 <= len(cand) <= 155:
                return cand

    trimmed = _truncate_at_word_boundary(mains[0], 155 - len(closers[2]))
    padded = f"{trimmed}. Delivering verified impact{closers[2]}".replace("..", ".")
    if 130 <= len(padded) <= 155:
        return padded
    return f"{_truncate_at_word_boundary(mains[0], 154)}.".replace("..", ".")


def generate_seo_metadata(
    project_data: dict,
    seo_config: dict,
) -> dict:
    """Generate baseline SEO metadata deterministically (title, meta, slug, links, schema)."""
    primary_kw = _clean_str(seo_config.get("primary_keyword"))
    if not primary_kw and project_data.get("seo_keywords"):
        kws = _clean_keyword_list(project_data.get("seo_keywords"))
        if kws:
            primary_kw = kws[0]

    raw_secondary = seo_config.get("secondary_keywords")
    secondary_kws = _clean_keyword_list(raw_secondary) if raw_secondary else []
    if not secondary_kws and project_data.get("seo_keywords"):
        kws = _clean_keyword_list(project_data.get("seo_keywords"))
        if primary_kw:
            secondary_kws = [k for k in kws if k.lower() != primary_kw.lower()]
        elif len(kws) > 1:
            secondary_kws = kws[1:]
    secondary_kws = secondary_kws[:6]

    client = _clean_str(project_data.get("client_name"))
    industry = _clean_str(project_data.get("client_industry"))
    project_name = _clean_str(project_data.get("project_name"))
    outcome = (
        _extract_clean_metric(project_data.get("results_quantitative"))
        or _extract_clean_metric(project_data.get("results_qualitative"))
    )

    title_tag = _build_seo_title(primary_kw, project_name, client)
    meta_desc = _build_meta_description(
        primary_kw,
        client,
        industry,
        outcome,
        secondary_kw=secondary_kws[0] if secondary_kws else "",
    )

    slug_base = primary_kw or f"{client} {industry}".strip() or project_name or "case-study"
    slug = re.sub(r"[^a-z0-9]+", "-", slug_base.lower()).strip("-") or "case-study"
    url_slug = f"/case-study/{slug}/"

    internal_links = _suggest_internal_links(project_data)
    schema = _generate_schema(title_tag, meta_desc, primary_kw)
    h1_topic = re.sub(r"\s*\|\s*Jaarvis.*$", "", title_tag, flags=re.IGNORECASE).strip()

    return {
        "title_tag": title_tag,
        "meta_description": meta_desc,
        "url_slug": url_slug,
        "primary_keyword": primary_kw,
        "secondary_keywords": secondary_kws,
        "h1": f"Case Study: {h1_topic}",
        "internal_links": internal_links,
        "canonical_url": f"https://jaarvis.com.au{url_slug}",
        "schema_markup": schema,
        "char_count": {"title": len(title_tag), "meta": len(meta_desc)},
    }


def _norm_meta_phrase(text: str) -> str:
    return " ".join(re.sub(r"[^\w\s]", " ", (text or "").lower().replace("-", " ")).split())


async def generate_seo_metadata_smart(
    project_data: dict,
    seo_config: dict,
) -> dict:
    """Generate natural, SEO-optimised title & meta via LLM with strict length/grounding fallback."""
    meta = generate_seo_metadata(project_data, seo_config)
    primary_kw = meta["primary_keyword"]
    sec_kws = meta["secondary_keywords"]

    facts = {
        k: v
        for k, v in (project_data or {}).items()
        if not k.startswith("_") and v is not None and str(v).strip().lower() not in {"__declined__", "none", "n/a"}
    }
    schema = """
{
  "title_tag": "50-65 chars SEO title containing primary keyword early and Jaarvis brand",
  "meta_description": "130-155 chars outcome-oriented meta description ending with a period"
}
"""
    prompt = f"""Write an SEO Title Tag and Meta Description for a Jaarvis Technologies B2B case study.

Approved Project Facts:
{json.dumps(facts, indent=2)}

SEO Targets:
- Primary keyword: {primary_kw or 'none'}
- Secondary keywords: {', '.join(sec_kws) if sec_kws else 'none'}

Strict Rules:
1. title_tag MUST be 50-65 characters long, preserve uppercase acronyms (AI, SaaS, ERP, CRM, RAG, API), include the primary keyword near the beginning (first 25 chars if possible), and include 'Jaarvis' (e.g. '| Jaarvis' or '| Jaarvis Case Study').
2. meta_description MUST be 130-155 characters long, end with a period, use an active outcome verb (delivered, automated, reduced, improved, built, optimised, engineered), include the primary keyword, naturally weave in the first secondary keyword if present, and reflect real outcomes from Approved Project Facts without inventing numbers or unstated claims.
3. Use Australian English and plain language (no hype buzzwords)."""

    try:
        res = await llm_client.structured_extraction(
            prompt=prompt,
            schema_description=schema,
            temperature=0.2,
            max_tokens=350,
        )
    except Exception as exc:
        logger.warning("Smart SEO metadata generation failed; using deterministic fallback: %s", exc)
        return meta

    if not isinstance(res, dict) or not res:
        return meta

    norm_pk = _norm_meta_phrase(primary_kw)

    cand_title = str(res.get("title_tag") or "").strip()
    if (
        50 <= len(cand_title) <= 65
        and "jaarvis" in cand_title.lower()
        and not any(ch in cand_title for ch in "[]")
        and (not norm_pk or norm_pk in _norm_meta_phrase(cand_title))
    ):
        meta["title_tag"] = cand_title
        h1_topic = re.sub(r"\s*\|\s*Jaarvis.*$", "", cand_title, flags=re.IGNORECASE).strip()
        meta["h1"] = f"Case Study: {h1_topic}"

    cand_meta = str(res.get("meta_description") or "").strip()
    if (
        130 <= len(cand_meta) <= 155
        and cand_meta.endswith(".")
        and ".." not in cand_meta
        and ",." not in cand_meta
        and not any(ch in cand_meta for ch in "[]")
        and (not norm_pk or norm_pk in _norm_meta_phrase(cand_meta))
        and any(v in cand_meta.lower() for v in _META_OUTCOME_VERBS)
    ):
        meta["meta_description"] = cand_meta

    meta["schema_markup"] = _generate_schema(meta["title_tag"], meta["meta_description"], primary_kw)
    meta["char_count"] = {"title": len(meta["title_tag"]), "meta": len(meta["meta_description"])}
    return meta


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
    """Suggest up to 2 contextual internal links based on solution and tech stack."""
    text = " ".join([
        (project_data.get("solution_description") or ""),
        (project_data.get("tech_stack") or ""),
        (project_data.get("key_functionalities") or ""),
    ]).lower()

    links = []
    seen_paths = set()
    for keyword, path in SERVICE_LINKS.items():
        # Match whole words/phrases so 'ai' does not match inside 'detail' or 'email'
        if re.search(r"\b" + re.escape(keyword) + r"\b", text) and path not in seen_paths:
            anchor = _SERVICE_ANCHORS.get(path, keyword.title())
            links.append({"anchor": anchor, "path": path, "url": f"https://jaarvis.com.au{path}"})
            seen_paths.add(path)

    # Always include at least one relevant service link
    if not links:
        default_path = "/our-services/custom-software-development/"
        links.append({
            "anchor": _SERVICE_ANCHORS[default_path],
            "path": default_path,
            "url": f"https://jaarvis.com.au{default_path}",
        })

    return links[:2]  # Keep internal linking focused (2 contextual links max)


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
