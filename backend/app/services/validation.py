"""Case study content validation.

Performs deterministic validation where possible to avoid extra LLM calls:
  - Banned vocabulary check
  - Australian English spelling check
  - SEO metadata length validation
  - Heading hierarchy validation
  - [CONFIRM] tag detection
  - Keyword stuffing detection
  - Internal link count
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Optional


# -----------------------------------------------------------------
# Brand compliance: banned words / phrases
# -----------------------------------------------------------------

BANNED_WORDS = [
    "cutting-edge", "state-of-the-art", "world-class", "best-in-class",
    "revolutionary", "game-changing", "game changer", "synergy", "synergistic",
    "leverage" , "holistic", "seamless", "robust",
    "end-to-end solutions", "one-stop shop", "next-gen", "turnkey",
    "unlock", "empower", "digital transformation",
    "ai-powered",  # Allowed only with specific explanation
    "new-edge",
]

# Australian English common substitutions (US → AU)
AU_ENGLISH_PAIRS = [
    ("realize", "realise"),
    ("organize", "organise"),
    ("optimize", "optimise"),
    ("analyze", "analyse"),
    ("color", "colour"),
    ("honor", "honour"),
    ("behavior", "behaviour"),
    ("favor", "favour"),
    ("labor", "labor"),  # Labor is correct in Australian political context
    ("center", "centre"),
    ("program", "programme"),  # In IT context 'program' is acceptable
]


@dataclass
class ValidationResult:
    valid: bool = True
    warnings: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    unconfirmed_claims: list[str] = field(default_factory=list)
    seo_issues: list[str] = field(default_factory=list)

    def add_warning(self, msg: str) -> None:
        self.warnings.append(msg)

    def add_error(self, msg: str) -> None:
        self.errors.append(msg)
        self.valid = False


def validate_case_study(
    draft: dict,
    seo_metadata: dict,
    project_data: Optional[dict] = None,
) -> ValidationResult:
    """Run all deterministic validation checks on the generated draft.

    Args:
        draft: The generated case study dict with 'content' key.
        seo_metadata: Generated SEO metadata dict.
        project_data: Optional structured project data for cross-checking claims/metrics.

    Returns:
        ValidationResult with warnings, errors, and specific issue lists.
    """
    result = ValidationResult()
    content = draft.get("content", "")
    sections = draft.get("sections", {})

    # Brand vocabulary checks
    _check_banned_words(content, result)

    # Australian English
    _check_australian_english(content, result)

    # Unconfirmed claims
    _check_confirm_tags(content, result)

    # Fabrication & fidelity guards
    _check_fabrication_risk(draft, result, project_data=project_data)

    # SEO metadata
    _check_seo_metadata(seo_metadata, result)

    # Heading structure
    _check_heading_hierarchy(content, result)

    # Keyword density (stuffing prevention)
    if seo_metadata.get("primary_keyword"):
        _check_keyword_density(content, seo_metadata["primary_keyword"], result)

    # Word count (adaptive when project_data is supplied)
    word_count = len(content.split())
    depth = classify_input_depth(project_data) if project_data is not None else "rich"
    min_words = 400 if depth == "sparse" else 800
    max_words = 600 if depth == "sparse" else 1500
    if word_count < min_words:
        result.add_warning(f"Word count is {word_count} — aim for {min_words}–{max_words:,} words.")
    elif word_count > max_words:
        result.add_warning(f"Word count is {word_count} — consider trimming to stay under {max_words:,} words.")

    return result


_SUBSTANTIVE_FIELDS = (
    "business_challenge",
    "existing_processes",
    "operational_consequences",
    "discovery_advice",
    "alternatives_considered",
    "solution_description",
    "key_functionalities",
    "tech_stack",
    "results_quantitative",
    "results_qualitative",
)


def classify_input_depth(project_data: Optional[dict]) -> str:
    """Classify project_data as 'rich' (800-1,200 words) or 'sparse' (400-600 words)."""
    if not project_data:
        return "rich"

    quant = str(project_data.get("results_quantitative") or "").strip()
    quant_lower = quant.lower()
    has_real_metrics = (
        bool(quant)
        and quant_lower not in {"__declined__", "none", "n/a", "no"}
        and not any(
            neg in quant_lower
            for neg in ("no verified", "qualitative only", "not available", "no metrics", "no numerical")
        )
        and bool(re.search(r"\d", quant))
    )

    total_words = 0
    populated_count = 0
    for field in _SUBSTANTIVE_FIELDS:
        val = project_data.get(field)
        if not val:
            continue
        s = str(val).strip()
        if not s or s.lower() in {"__declined__", "none", "n/a", "no"}:
            continue
        populated_count += 1
        total_words += len(s.split())

    if (has_real_metrics and populated_count >= 6 and total_words >= 70) or (
        populated_count >= 7 and total_words >= 120
    ):
        return "rich"
    return "sparse"


def _check_banned_words(content: str, result: ValidationResult) -> None:
    lower = content.lower()
    for word in BANNED_WORDS:
        if word in lower:
            result.add_warning(f"Banned vocabulary detected: '{word}' — replace with plain language.")


def _check_australian_english(content: str, result: ValidationResult) -> None:
    lower = content.lower()
    for us_word, au_word in AU_ENGLISH_PAIRS:
        # Use word boundary matching
        pattern = r"\b" + re.escape(us_word) + r"\b"
        if re.search(pattern, lower):
            result.add_warning(f"Use Australian English: '{us_word}' → '{au_word}'.")


def _check_confirm_tags(content: str, result: ValidationResult) -> None:
    tags = re.findall(r"\[CONFIRM[^\]]*\]", content, re.IGNORECASE)
    for tag in tags:
        result.unconfirmed_claims.append(tag)
    if tags:
        result.add_warning(
            f"{len(tags)} unconfirmed claim(s) remain in the draft — verify before publishing."
        )


def find_missing_quantitative_metrics(content: str, project_data: Optional[dict]) -> list[str]:
    """Return numeric figures (e.g. '36%', '4X') stated in results_quantitative that are absent from content."""
    if not project_data:
        return []
    raw = project_data.get("results_quantitative")
    if not raw or str(raw).strip().lower() in {"__declined__", "none", "n/a", "no"}:
        return []
    raw_str = str(raw)
    # Match percentages, multipliers (4X), or numbers with units
    tokens = re.findall(r"\b\d+(?:\.\d+)?%|\b\d+(?:\.\d+)?[xX]\b", raw_str)
    content_lower = content.lower()
    missing: list[str] = []
    seen: set[str] = set()
    for tok in tokens:
        t_low = tok.lower()
        if t_low not in seen and t_low not in content_lower:
            seen.add(t_low)
            missing.append(tok)
    return missing


def _normalize_kw_text(text: str) -> str:
    cleaned = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", text or "")
    cleaned = re.sub(r"[-–—/]+", " ", cleaned)
    cleaned = re.sub(r"[^\w\s]", " ", cleaned)
    return " ".join(cleaned.lower().split())


def collect_keyword_grounding_issues(
    content: str,
    seo_metadata: Optional[dict],
) -> list[str]:
    """Check deterministically whether primary/secondary keywords appear in body and subheadings."""
    if not seo_metadata or not content:
        return []

    issues: list[str] = []
    norm_full = _normalize_kw_text(content)
    h1_matches = re.findall(r"^#\s+(.+)$", content, re.MULTILINE)
    subheadings = re.findall(r"^#{2,3}\s+(.+)$", content, re.MULTILINE)
    norm_subheadings = [_normalize_kw_text(h) for h in subheadings]

    primary_kw = str(seo_metadata.get("primary_keyword") or "").strip()
    norm_primary = _normalize_kw_text(primary_kw)
    if norm_primary:
        if h1_matches and not any(norm_primary in _normalize_kw_text(h) for h in h1_matches):
            issues.append(f"Primary keyword '{primary_kw}' is missing from the # H1 heading.")
        # Check body occurrences (beyond just title)
        body_after_h1 = re.sub(r"^#\s+.+$", "", content, count=1, flags=re.MULTILINE)
        body_norm = _normalize_kw_text(body_after_h1)
        body_count = len(re.findall(rf"\b{re.escape(norm_primary)}\b", body_norm))
        if body_count < 2:
            issues.append(
                f"Primary keyword '{primary_kw}' appears only {body_count} time(s) in body text — "
                "include it naturally in the Executive Summary opening and body sections (2–4 total occurrences)."
            )

    sec_kws = [str(k).strip() for k in (seo_metadata.get("secondary_keywords") or []) if str(k).strip()]
    for sec in sec_kws:
        norm_sec = _normalize_kw_text(sec)
        if norm_sec and norm_sec not in norm_full:
            issues.append(
                f"Secondary keyword '{sec}' is missing from the draft — "
                "weave it naturally into body prose or a relevant ## H2 / ### H3 subheading where factually supported."
            )

    if sec_kws:
        has_sec_heading = any(
            _normalize_kw_text(sec) in h
            for sec in sec_kws
            for h in norm_subheadings
            if _normalize_kw_text(sec)
        )
        if not has_sec_heading and subheadings:
            issues.append(
                f"Include at least one secondary keyword ({', '.join(sec_kws[:2])}) naturally in a ## H2 or ### H3 subheading."
            )
    elif norm_primary and subheadings and not any(norm_primary in h for h in norm_subheadings):
        issues.append(f"Include primary keyword '{primary_kw}' naturally in at least one ## H2 subheading.")

    return issues


def collect_deterministic_grounding_issues(
    content: str,
    project_data: Optional[dict] = None,
    seo_metadata: Optional[dict] = None,
) -> list[str]:
    """Collect deterministic grounding, brand, spelling, and keyword issues for post-generation review."""
    tmp = ValidationResult()
    _check_banned_words(content, tmp)
    _check_australian_english(content, tmp)
    _check_fabrication_risk({"content": content}, tmp, project_data=project_data)
    issues = list(tmp.warnings)
    if seo_metadata is not None:
        issues.extend(collect_keyword_grounding_issues(content, seo_metadata))
    return issues


def _check_fabrication_risk(
    draft: dict,
    result: ValidationResult,
    project_data: Optional[dict] = None,
) -> None:
    """Check for patterns that suggest fabricated or omitted data."""
    content = draft.get("content", "")
    quant_confirmed = (
        project_data is not None
        and project_data.get("_evidence", {}).get("results_quantitative") in {"verified", "user_confirmed"}
    )

    # Look for suspiciously round ROI numbers without [CONFIRM] (unless confirmed in project_data)
    if not quant_confirmed:
        roi_patterns = re.findall(r"\b\d+[xX]\s*ROI\b", content)
        for pattern in roi_patterns:
            if "[CONFIRM]" not in content[max(0, content.find(pattern) - 20):content.find(pattern) + 50]:
                result.add_warning(f"ROI claim '{pattern}' should be verified and tagged [CONFIRM] if unconfirmed.")

    # Check if any quantitative metric from Project Data was silently dropped
    for missing_metric in find_missing_quantitative_metrics(content, project_data):
        result.add_warning(
            f"Reported metric '{missing_metric}' from Project Data is missing in the draft."
        )

    # Testimonial without attribution
    if '"' in content and "CONFIRM with client" not in content:
        quote_pattern = re.findall(r'"[^"]{20,}"', content)
        if quote_pattern:
            result.add_warning(
                "Quoted text found — ensure it is an approved client testimonial "
                "or is tagged [CONFIRM with client]."
            )

    # Check for ungrounded speculative deployment and time-delta claims
    speculative_phrases = [
        (r"\bshadow mode\b", "Deployment mode 'shadow mode' detected — verify this was explicitly implemented."),
        (r"\bfrom hours to minutes\b", "Specific time reduction 'from hours to minutes' detected — verify this metric was provided."),
        (r"\btop 20 queries\b", "Granular claim 'top 20 queries' detected — verify this analysis was conducted."),
    ]
    for pattern, warning_msg in speculative_phrases:
        if re.search(pattern, content, re.IGNORECASE):
            result.add_warning(warning_msg)


def _check_seo_metadata(seo: dict, result: ValidationResult) -> None:
    title_len = len(seo.get("title_tag", ""))
    meta_len = len(seo.get("meta_description", ""))

    if title_len < 50:
        result.seo_issues.append(f"Title tag is {title_len} chars — aim for 50–65.")
    elif title_len > 65:
        result.seo_issues.append(f"Title tag is {title_len} chars — reduce to under 65.")

    if meta_len < 130:
        result.seo_issues.append(f"Meta description is {meta_len} chars — aim for 130–155.")
    elif meta_len > 155:
        result.seo_issues.append(f"Meta description is {meta_len} chars — trim to under 155.")

    if not seo.get("primary_keyword"):
        result.seo_issues.append("No primary keyword set.")

    for issue in result.seo_issues:
        result.add_warning(issue)


def _check_heading_hierarchy(content: str, result: ValidationResult) -> None:
    """Basic heading hierarchy check using Markdown-style headings."""
    h1_count = len(re.findall(r"^#\s+", content, re.MULTILINE))
    if h1_count > 1:
        result.add_warning(f"Multiple H1 headings ({h1_count}) detected — use exactly one H1.")
    if h1_count == 0:
        result.add_warning("No H1 heading found in the case study content.")


def _check_keyword_density(content: str, keyword: str, result: ValidationResult) -> None:
    words = content.lower().split()
    keyword_words = keyword.lower().split()
    kw_count = sum(
        1
        for i in range(len(words) - len(keyword_words) + 1)
        if words[i : i + len(keyword_words)] == keyword_words
    )
    if len(words) > 0:
        density = (kw_count * len(keyword_words)) / len(words) * 100
        if density > 3.0:
            result.add_warning(
                f"Keyword '{keyword}' appears at {density:.1f}% density — reduce to avoid stuffing (aim under 2%)."
            )
