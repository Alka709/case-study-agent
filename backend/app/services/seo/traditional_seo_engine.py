"""Custom Traditional SEO Scoring Engine for Jaarvis Technologies.

Assesses unpublished case study drafts across 9 weighted dimensions:
  1. SEO title (length, keyword placement, relevance)             [10 pts]
  2. Meta description (length, keyword usage, relevance)          [10 pts]
  3. Keyword optimisation (placement, frequency, relevance)       [20 pts]
  4. Heading structure (H1, H2, H3 hierarchy)                     [10 pts]
  5. Search intent and content relevance                          [15 pts]
  6. Content quality and readability                              [15 pts]
  7. Internal linking                                             [5 pts]
  8. Image optimisation and alt text                              [5 pts]
  9. Trust and credibility                                        [10 pts]
  Total:                                                         [100 pts]

Uses a hybrid evaluation model:
  - Deterministic Python checks for exact lengths, keyword placement,
    heading hierarchy, keyword density, internal links, alt text, banned words.
  - LLM qualitative evaluation for search intent alignment, topical depth,
    readability nuance, and authentic trustworthiness.
"""

from __future__ import annotations

import logging
import math
import re
from datetime import datetime, timezone
from typing import Any, Optional

from app.models.traditional_seo import (
    DimensionDetail,
    TraditionalSEOAssessment,
    TraditionalSEORecommendation,
)
from app.services.llm_client import structured_extraction
from app.services.seo.seo_service import _clean_keyword_list, _clean_str
from app.services.validation import AU_ENGLISH_PAIRS, BANNED_WORDS

logger = logging.getLogger(__name__)


# -----------------------------------------------------------------------------
# Dimension Weights & Helpers
# -----------------------------------------------------------------------------

DIMENSION_WEIGHTS = {
    "seo_title": 10,
    "meta_description": 10,
    "keyword_optimisation": 20,
    "heading_structure": 10,
    "search_intent": 15,
    "content_quality": 15,
    "internal_linking": 5,
    "image_optimisation": 5,
    "trust_credibility": 10,
}

DIMENSION_NAMES = {
    "seo_title": "SEO Title",
    "meta_description": "Meta Description",
    "keyword_optimisation": "Keyword Optimisation",
    "heading_structure": "Heading Structure",
    "search_intent": "Search Intent & Content Relevance",
    "content_quality": "Content Quality & Readability",
    "internal_linking": "Internal Linking",
    "image_optimisation": "Image Optimisation & Alt Text",
    "trust_credibility": "Trust & Credibility",
}


def _calc_grade(score: int) -> str:
    """Calculate letter grade from overall score out of 100."""
    if score >= 90:
        return "A"
    if score >= 80:
        return "B"
    if score >= 70:
        return "C"
    if score >= 60:
        return "D"
    return "F"


def _verdict_from_pct(pct: float) -> str:
    if pct >= 80:
        return "Good"
    if pct >= 60:
        return "Needs Improvement"
    return "Critical Issue"


# -----------------------------------------------------------------------------
# Deterministic Evaluators
# -----------------------------------------------------------------------------

def _normalize_for_kw_match(text: str) -> str:
    """Normalize text for robust keyword matching across cases, hyphens, and markdown."""
    if not text:
        return ""
    # Strip markdown links e.g. [text](url) -> text
    t = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", text)
    # Strip markdown bold/italic/code/headings
    t = re.sub(r"[\*\_`#]", " ", t)
    # Convert hyphens, dashes, slashes to space
    t = re.sub(r"[-–—/]+", " ", t)
    # Strip punctuation other than letters/digits
    t = re.sub(r"[^\w\s]", " ", t)
    return " ".join(t.lower().split())


def _matches_kw(text: str, kw: str) -> bool:
    """Check if text contains the keyword directly, normalized, or with stop words."""
    if not kw or not text:
        return False
    clean_kw = _clean_str(kw)
    if not clean_kw:
        return False

    # 1. Direct lowercase substring check
    if clean_kw.lower() in text.lower():
        return True

    # 2. Normalized check (handles hyphens, markdown asterisks, case differences)
    norm_kw = _normalize_for_kw_match(clean_kw)
    norm_text = _normalize_for_kw_match(text)
    if not norm_kw or not norm_text:
        return False
    if norm_kw in norm_text:
        return True

    # 3. Flexible phrase check allowing optional connector words
    tokens = [re.escape(w) for w in norm_kw.split() if w not in ("in", "for", "at", "of", "the", "and", "a", "an", "with", "to")]
    if len(tokens) >= 2:
        pattern = r"\b" + r"\b(?:\s+\w+){0,2}\s+\b".join(tokens) + r"\b"
        return bool(re.search(pattern, norm_text))
    return False


def evaluate_seo_title(
    title: str,
    primary_kw: str,
    weight: int = 10,
) -> DimensionDetail:
    """Evaluate SEO title: character length (50-65), keyword placement, and brand."""
    score = 0.0
    good: list[str] = []
    issues: list[str] = []
    examples: list[str] = []
    deductions: list[str] = []

    clean_title = (title or "").strip()
    title_len = len(clean_title)

    if not clean_title:
        deductions.append("Missing SEO title tag (lost 10 pts).")
        issues.append("No title tag specified for this case study.")
        return DimensionDetail(
            key="seo_title",
            name=DIMENSION_NAMES["seo_title"],
            weight=weight,
            score=0.0,
            percentage=0.0,
            verdict="Critical Issue",
            summary="Title tag is missing entirely.",
            good_practices=[],
            issues=issues,
            examples=[],
            deductions=deductions,
        )

    examples.append(f'Current Title: "{clean_title}" ({title_len} characters)')

    # 1. Length (4 pts)
    if 50 <= title_len <= 65:
        score += 4.0
        good.append(f"Title length ({title_len} chars) is optimal (50–65 chars).")
    elif 40 <= title_len < 50:
        score += 2.5
        issues.append(f"Title length ({title_len} chars) is slightly short (aim for 50–65).")
        deductions.append("Title slightly short (-1.5 pts).")
    elif 65 < title_len <= 75:
        score += 2.5
        issues.append(f"Title length ({title_len} chars) slightly exceeds 65 characters and may truncate in SERPs.")
        deductions.append("Title slightly long (-1.5 pts).")
    else:
        score += 1.0
        if title_len < 40:
            issues.append(f"Title length ({title_len} chars) is significantly too short (recommended: 50–65 chars).")
            deductions.append("Title length significantly too short (-3 pts).")
        else:
            issues.append(f"Title length ({title_len} chars) is excessively long (recommended: 50–65 chars).")
            deductions.append("Title length excessively long (-3 pts).")

    # 2. Keyword Placement (4 pts)
    kw_clean = _clean_str(primary_kw)
    lower_title = clean_title.lower()

    if kw_clean:
        norm_kw = _normalize_for_kw_match(kw_clean)
        norm_title = _normalize_for_kw_match(clean_title)
        idx = norm_title.find(norm_kw)
        if idx != -1 and idx <= 25:
            score += 4.0
            good.append(f"Primary keyword '{kw_clean}' appears near the beginning of the title tag.")
        elif idx != -1 or _matches_kw(clean_title, kw_clean):
            score += 3.5
            good.append(f"Primary keyword phrase matches in the title tag.")
        else:
            tokens = [w for w in norm_kw.split() if len(w) > 3]
            matched = [w for w in tokens if w in norm_title]
            if len(matched) >= len(tokens) * 0.5 and tokens:
                score += 2.0
                issues.append(f"Only partial keyword terms ({', '.join(matched)}) found in title tag.")
                deductions.append("Incomplete primary keyword in title (-2 pts).")
            else:
                score += 0.0
                issues.append(f"Primary keyword '{kw_clean}' is missing from the title tag.")
                deductions.append("Primary keyword missing from title (-4 pts).")
    else:
        score += 1.0
        issues.append("No primary keyword specified to assess title keyword placement.")
        deductions.append("No primary keyword defined (-3 pts).")

    # 3. Brand presence (2 pts)
    if "jaarvis" in lower_title:
        score += 2.0
        good.append("Includes Jaarvis brand name.")
    else:
        score += 0.5
        issues.append("Missing 'Jaarvis' brand marker (e.g. '| Jaarvis Case Study').")
        deductions.append("Brand name missing from title (-1.5 pts).")

    score = min(float(weight), round(score, 1))
    pct = round((score / weight) * 100, 1)

    return DimensionDetail(
        key="seo_title",
        name=DIMENSION_NAMES["seo_title"],
        weight=weight,
        score=score,
        percentage=pct,
        verdict=_verdict_from_pct(pct),
        summary=f"Title is {title_len} chars with {score}/{weight} points earned.",
        good_practices=good,
        issues=issues,
        examples=examples,
        deductions=deductions,
    )


def _extract_opening_body_text(content: str, max_words: int = 180) -> str:
    """Extract opening narrative body text from case study markdown.

    Skips H1/H2 headings, frontmatter / blockquote metadata, and markdown table rows.
    """
    lines = content.splitlines()
    body_lines: list[str] = []
    in_table = False

    for line in lines:
        stripped = line.strip()
        if not stripped:
            continue
        # Skip headings
        if stripped.startswith("#"):
            continue
        # Skip markdown table rows or dividers
        if stripped.startswith("|") or stripped.endswith("|") or set(stripped).issubset({"-", "|", ":", " "}):
            in_table = True
            continue
        else:
            in_table = False

        # Skip blockquote or horizontal rule
        if stripped.startswith(">") or set(stripped).issubset({"-", "*", "_"}):
            continue

        body_lines.append(stripped)
        if len(" ".join(body_lines).split()) >= max_words:
            break

    extracted = " ".join(body_lines)
    if not extracted:
        # Fallback to first non-empty words
        extracted = " ".join(content.split()[:max_words])
    return extracted


def evaluate_meta_description(
    meta_desc: str,
    primary_kw: str,
    secondary_kws: list[str],
    weight: int = 10,
) -> DimensionDetail:
    """Evaluate meta description: length (130-155), keyword usage, outcome verbs."""
    score = 0.0
    good: list[str] = []
    issues: list[str] = []
    examples: list[str] = []
    deductions: list[str] = []

    clean_meta = (meta_desc or "").strip()
    meta_len = len(clean_meta)

    if not clean_meta:
        deductions.append("Missing meta description (lost 10 pts).")
        issues.append("No meta description specified for this case study.")
        return DimensionDetail(
            key="meta_description",
            name=DIMENSION_NAMES["meta_description"],
            weight=weight,
            score=0.0,
            percentage=0.0,
            verdict="Critical Issue",
            summary="Meta description is missing entirely.",
            good_practices=[],
            issues=issues,
            examples=[],
            deductions=deductions,
        )

    examples.append(f'Current Meta: "{clean_meta}" ({meta_len} characters)')

    # 1. Length (4 pts)
    if 130 <= meta_len <= 155:
        score += 4.0
        good.append(f"Meta description length ({meta_len} chars) is optimal (130–155 chars).")
    elif 110 <= meta_len < 130:
        score += 2.5
        issues.append(f"Meta description ({meta_len} chars) is slightly short (aim for 130–155).")
        deductions.append("Meta description slightly short (-1.5 pts).")
    elif 155 < meta_len <= 170:
        score += 2.5
        issues.append(f"Meta description ({meta_len} chars) exceeds 155 chars and will be truncated in search snippets.")
        deductions.append("Meta description exceeds 155 chars (-1.5 pts).")
    else:
        score += 1.0
        issues.append(f"Meta description ({meta_len} chars) is significantly out of recommended bounds.")
        deductions.append("Meta description length poor (-3 pts).")

    # 2. Keyword Presence (3.5 pts)
    lower_meta = clean_meta.lower()
    kw_clean = _clean_str(primary_kw)

    if kw_clean and (kw_clean in lower_meta or _matches_kw(clean_meta, kw_clean)):
        score += 2.5
        good.append(f"Primary keyword '{kw_clean}' is included in the meta description.")
    elif kw_clean:
        norm_kw = _normalize_for_kw_match(kw_clean)
        norm_meta = _normalize_for_kw_match(clean_meta)
        tokens = [w for w in norm_kw.split() if len(w) > 3]
        matched = [w for w in tokens if w in norm_meta]
        if len(matched) >= len(tokens) * 0.5 and tokens:
            score += 1.5
            good.append(f"Related primary keyword terms ({', '.join(matched)}) appear in meta description.")
        else:
            issues.append(f"Primary keyword '{kw_clean}' is missing from the meta description.")
            deductions.append("Primary keyword missing from meta description (-2.5 pts).")

    # Check secondary keywords
    clean_sec = _clean_keyword_list(secondary_kws or [])
    found_sec = [s for s in clean_sec if _matches_kw(clean_meta, s)]
    if found_sec:
        score += 1.0
        good.append(f"Secondary keyword ('{found_sec[0]}') reinforced in meta description.")
    elif clean_sec:
        score += 0.5

    # 3. Value Proposition / Outcome orientation (2.5 pts)
    outcome_words = ["helped", "delivered", "reduced", "improved", "automated", "built", "optimised", "engineered", "achieved"]
    matched_outcomes = [w for w in outcome_words if w in lower_meta]
    if matched_outcomes:
        score += 2.5
        good.append(f"Includes action/outcome terms ('{matched_outcomes[0]}') to encourage search clicks.")
    else:
        score += 1.0
        issues.append("Meta description lacks concrete outcome or action verbs.")
        deductions.append("Meta description lacks action/outcome orientation (-1.5 pts).")

    score = min(float(weight), round(score, 1))
    pct = round((score / weight) * 100, 1)

    return DimensionDetail(
        key="meta_description",
        name=DIMENSION_NAMES["meta_description"],
        weight=weight,
        score=score,
        percentage=pct,
        verdict=_verdict_from_pct(pct),
        summary=f"Meta description is {meta_len} chars with {score}/{weight} points earned.",
        good_practices=good,
        issues=issues,
        examples=examples,
        deductions=deductions,
    )


def evaluate_keyword_optimisation(
    content: str,
    title: str,
    primary_kw: str,
    secondary_kws: list[str],
    weight: int = 20,
) -> DimensionDetail:
    """Evaluate keyword placement, frequency, density, and stuffing guard."""
    score = 0.0
    good: list[str] = []
    issues: list[str] = []
    examples: list[str] = []
    deductions: list[str] = []

    kw_clean = _clean_str(primary_kw)
    if not kw_clean:
        deductions.append("No target primary keyword provided (lost 18 pts).")
        issues.append("Primary target keyword is unset. Set a primary keyword to evaluate keyword optimisation.")
        return DimensionDetail(
            key="keyword_optimisation",
            name=DIMENSION_NAMES["keyword_optimisation"],
            weight=weight,
            score=2.0,
            percentage=10.0,
            verdict="Critical Issue",
            summary="No primary keyword set for this case study.",
            good_practices=[],
            issues=issues,
            examples=[],
            deductions=deductions,
        )

    lower_content = content.lower()
    clean_text = re.sub(r"[^\w\s]", " ", lower_content)
    words = clean_text.split()
    word_count = len(words)
    kw_words = [w for w in re.sub(r"[^\w\s]", " ", kw_clean.lower()).split() if w]
    kw_len = len(kw_words)

    # Count occurrences across body
    kw_count = 0
    if kw_len > 0:
        for i in range(len(words) - kw_len + 1):
            if words[i : i + kw_len] == kw_words:
                kw_count += 1

    density = (kw_count * kw_len / max(1, word_count)) * 100
    examples.append(f"Primary Keyword: '{kw_clean}' | Count: {kw_count} times | Density: {density:.2f}% | Total words: {word_count}")

    # 1. Placement in H1 (5 pts)
    h1_matches = re.findall(r"^#\s+(.+)$", content, re.MULTILINE)
    h1_clean_matches = [re.sub(r"[*_`]", "", h).strip() for h in h1_matches]
    h1_has_kw = any(_matches_kw(h, kw_clean) for h in h1_clean_matches)
    if h1_has_kw:
        score += 5.0
        good.append(f"Primary keyword integrated naturally in H1 heading.")
    else:
        norm_kw = _normalize_for_kw_match(kw_clean)
        tokens = [w for w in norm_kw.split() if len(w) > 3]
        partial_h1 = any(any(t in _normalize_for_kw_match(h) for t in tokens) for h in h1_clean_matches)
        if partial_h1:
            score += 2.5
            issues.append(f"H1 heading contains partial terms of '{kw_clean}' but not the complete phrase.")
            deductions.append("Incomplete primary keyword in H1 (-2.5 pts).")
        else:
            issues.append(f"Primary keyword '{kw_clean}' missing from H1 heading.")
            deductions.append("Primary keyword missing in H1 (-5 pts).")

    # 2. Placement in Introduction (first narrative paragraph / opening 180 body words) (5 pts)
    opening_text = _extract_opening_body_text(content, max_words=180)
    if _matches_kw(opening_text, kw_clean):
        score += 5.0
        good.append("Primary keyword appears within the opening section narrative.")
    else:
        norm_kw = _normalize_for_kw_match(kw_clean)
        tokens = [w for w in norm_kw.split() if len(w) > 3]
        partial_intro = sum(1 for t in tokens if t in _normalize_for_kw_match(opening_text))
        if tokens and partial_intro >= len(tokens) * 0.6:
            score += 3.0
            good.append("Related primary keyword concepts introduced in opening section narrative.")
        else:
            issues.append(f"Primary keyword '{kw_clean}' does not appear in the opening section narrative.")
            deductions.append("Primary keyword not introduced early in opening section (-5 pts).")

    # 3. Frequency & Density (5 pts)
    # Handle multi-word phrases vs single/two-word keywords
    if kw_len >= 3:
        # For 3+ word phrases, natural frequency (2-5 occurrences) is optimal; density math can be artificially inflated by phrase length
        if 2 <= kw_count <= 5:
            score += 5.0
            good.append(f"Primary keyphrase appears {kw_count} times naturally across the narrative (optimal: 2–5 times).")
        elif kw_count == 1:
            score += 3.5
            issues.append(f"Primary keyphrase appears only once in body content — reinforce 1–2 more times in solution/results.")
            deductions.append("Primary keyphrase underrepresented in body text (-1.5 pts).")
        elif kw_count > 5 and density > 3.0:
            score += 2.0
            issues.append(f"Primary keyphrase appears {kw_count} times (density {density:.2f}%) — risk of repetitive keyword stuffing.")
            deductions.append("Primary keyphrase overused (-3 pts).")
        elif kw_count == 0:
            issues.append(f"Primary keyword '{kw_clean}' never appears in body content.")
            deductions.append("Primary keyword completely absent in body text (-5 pts).")
        else:
            score += 4.0
            good.append(f"Primary keyphrase frequency ({kw_count} times) is well-distributed.")
    else:
        # Standard density thresholds for shorter keywords
        if 0.6 <= density <= 2.5:
            score += 5.0
            good.append(f"Keyword density ({density:.2f}%) is in the natural, safe zone (0.6%–2.5%).")
        elif kw_count > 0 and density < 0.6:
            score += 3.0
            issues.append(f"Keyword density ({density:.2f}%) is slightly low — consider using the keyword 1–2 more times.")
            deductions.append("Keyword density slightly low (-2 pts).")
        elif density > 2.5:
            score += 1.5
            issues.append(f"Keyword density ({density:.2f}%) is too high (> 2.5%) — risk of keyword stuffing.")
            deductions.append("Keyword density exceeds safe threshold (-3.5 pts).")
        elif kw_count == 0:
            issues.append(f"Primary keyword '{kw_clean}' never appears in body content.")
            deductions.append("Primary keyword completely absent in body text (-5 pts).")

    # 4. Secondary Keywords (3 pts)
    clean_sec = _clean_keyword_list(secondary_kws or [])
    if clean_sec:
        found_sec = [s for s in clean_sec if _matches_kw(content, s)]
        if len(found_sec) >= min(2, len(clean_sec)):
            score += 3.0
            good.append(f"Secondary keywords supported ({', '.join(found_sec)}).")
        elif len(found_sec) > 0:
            score += 2.0
            good.append(f"Secondary keyword '{found_sec[0]}' present in content.")
        else:
            issues.append(f"None of the {len(clean_sec)} secondary keywords appear in the draft.")
            deductions.append("Secondary keywords not incorporated (-1.5 pts).")
    else:
        score += 3.0

    # 5. Placement in H2 Subheadings (2 pts - Advisory, not punitive deduction)
    h2_matches = re.findall(r"^##\s+(.+)$", content, re.MULTILINE)
    h2_clean_matches = [re.sub(r"[*_`]", "", h).strip() for h in h2_matches]
    h2_has_kw = any(_matches_kw(h, kw_clean) for h in h2_clean_matches)
    if h2_has_kw:
        score += 2.0
        good.append("Primary keyword appears in at least one H2 subheading.")
    else:
        norm_kw = _normalize_for_kw_match(kw_clean)
        tokens = [w for w in norm_kw.split() if len(w) > 3]
        partial_h2 = any(any(t in _normalize_for_kw_match(h) for t in tokens) for h in h2_clean_matches)
        if partial_h2:
            score += 1.5
            good.append("Related terms of primary keyword found in H2 subheadings.")
        else:
            score += 1.0
            issues.append(f"Optional optimization: Consider weaving the primary keyword '{kw_clean}' into one H2 subheading if natural.")

    score = min(float(weight), round(score, 1))
    pct = round((score / weight) * 100, 1)

    return DimensionDetail(
        key="keyword_optimisation",
        name=DIMENSION_NAMES["keyword_optimisation"],
        weight=weight,
        score=score,
        percentage=pct,
        verdict=_verdict_from_pct(pct),
        summary=f"Keyword '{kw_clean}' density {density:.2f}% with {score}/{weight} points earned.",
        good_practices=good,
        issues=issues,
        examples=examples,
        deductions=deductions,
    )


def evaluate_heading_structure(
    content: str,
    weight: int = 10,
) -> DimensionDetail:
    """Evaluate heading hierarchy: single H1, presence of H2/H3, structure logical flow."""
    score = 0.0
    good: list[str] = []
    issues: list[str] = []
    examples: list[str] = []
    deductions: list[str] = []

    h1_matches = re.findall(r"^#\s+(.+)$", content, re.MULTILINE)
    h2_matches = re.findall(r"^##\s+(.+)$", content, re.MULTILINE)
    h3_matches = re.findall(r"^###\s+(.+)$", content, re.MULTILINE)

    examples.append(f"Headings found: {len(h1_matches)} H1, {len(h2_matches)} H2, {len(h3_matches)} H3.")

    # 1. H1 Count (4 pts)
    if len(h1_matches) == 1:
        score += 4.0
        good.append(f'Exactly one H1 heading found: "{h1_matches[0]}".')
    elif len(h1_matches) > 1:
        score += 1.5
        issues.append(f"Multiple H1 headings ({len(h1_matches)}) detected. Search engines expect a single H1 per page.")
        deductions.append(f"Multiple H1 headings detected (-2.5 pts).")
    else:
        issues.append("No H1 heading found in the content.")
        deductions.append("Missing H1 heading (-4 pts).")

    # 2. H2 Sections (4 pts)
    if len(h2_matches) >= 3:
        score += 4.0
        good.append(f"Strong content hierarchy with {len(h2_matches)} H2 subheadings organizing the narrative.")
    elif len(h2_matches) in (1, 2):
        score += 2.5
        issues.append(f"Only {len(h2_matches)} H2 subheadings found — case studies benefit from distinct sections (Challenge, Solution, Results, Architecture).")
        deductions.append("Insufficient H2 subheadings (-1.5 pts).")
    else:
        issues.append("No H2 subheadings found to organize the content.")
        deductions.append("Missing H2 subheadings (-4 pts).")

    # 3. Hierarchy flow & formatting (2 pts)
    if len(h3_matches) > 0 and len(h2_matches) == 0:
        issues.append("H3 headings appear without any preceding H2 (skipped hierarchy).")
        deductions.append("Skipped heading hierarchy (-2 pts).")
    elif len(h2_matches) >= 2:
        score += 2.0
        good.append("Clean heading hierarchy without skipped heading levels.")
    else:
        score += 1.0

    score = min(float(weight), round(score, 1))
    pct = round((score / weight) * 100, 1)

    return DimensionDetail(
        key="heading_structure",
        name=DIMENSION_NAMES["heading_structure"],
        weight=weight,
        score=score,
        percentage=pct,
        verdict=_verdict_from_pct(pct),
        summary=f"{len(h1_matches)} H1 and {len(h2_matches)} H2s evaluated with {score}/{weight} points earned.",
        good_practices=good,
        issues=issues,
        examples=examples,
        deductions=deductions,
    )


def evaluate_internal_linking(
    content: str,
    seo_metadata: dict,
    weight: int = 5,
) -> DimensionDetail:
    """Evaluate internal links to Jaarvis service/solution pages."""
    score = 0.0
    good: list[str] = []
    issues: list[str] = []
    examples: list[str] = []
    deductions: list[str] = []

    # Find markdown links: [text](url)
    md_links = re.findall(r"\[([^\]]+)\]\(([^)]+)\)", content)
    metadata_links = seo_metadata.get("internal_links", []) if seo_metadata else []

    total_links = len(md_links) + len(metadata_links)
    examples.append(f"Internal links found in content: {len(md_links)} | In metadata: {len(metadata_links)}")

    if len(md_links) >= 2 or (len(md_links) >= 1 and len(metadata_links) >= 1):
        score = 5.0
        good.append("Includes 2+ internal links connecting case study to Jaarvis service offerings.")
        for anchor, url in md_links[:3]:
            good.append(f"Linked: '{anchor}' → `{url}`")
    elif len(md_links) == 1 or len(metadata_links) >= 2:
        score = 3.5
        good.append("Has at least one internal service link.")
        issues.append("Consider adding 1–2 more contextual internal links to relevant Jaarvis practice areas.")
        deductions.append("Fewer than 2 internal links in draft body (-1.5 pts).")
    elif len(metadata_links) == 1:
        score = 2.0
        issues.append("Internal links are suggested in metadata but not embedded in markdown content.")
        deductions.append("Internal links not yet inserted into content body (-3 pts).")
    else:
        score = 0.5
        issues.append("No internal links found linking to Jaarvis service pages.")
        deductions.append("Missing internal links (-4.5 pts).")

    score = min(float(weight), round(score, 1))
    pct = round((score / weight) * 100, 1)

    return DimensionDetail(
        key="internal_linking",
        name=DIMENSION_NAMES["internal_linking"],
        weight=weight,
        score=score,
        percentage=pct,
        verdict=_verdict_from_pct(pct),
        summary=f"{total_links} internal link(s) found with {score}/{weight} points earned.",
        good_practices=good,
        issues=issues,
        examples=examples,
        deductions=deductions,
    )


def evaluate_image_optimisation(
    content: str,
    image_briefs: list[dict],
    primary_kw: str,
    weight: int = 5,
) -> DimensionDetail:
    """Evaluate image briefs, placements, and alt text."""
    score = 0.0
    good: list[str] = []
    issues: list[str] = []
    examples: list[str] = []
    deductions: list[str] = []

    briefs = image_briefs or []
    examples.append(f"Image & diagram briefs defined: {len(briefs)}")

    if len(briefs) >= 2:
        score += 3.0
        good.append(f"Includes {len(briefs)} visual asset briefs (e.g. architecture diagram, workflow showcase).")
    elif len(briefs) == 1:
        score += 2.0
        good.append("Includes 1 image brief.")
        issues.append("Add a secondary visual brief (e.g. solution architecture diagram).")
        deductions.append("Only 1 visual brief (-1 pt).")
    else:
        issues.append("No image or diagram briefs defined for this case study.")
        deductions.append("No image briefs or visual plans (-3.5 pts).")

    # Check alt text quality
    alt_texts = [b.get("alt_text", "") for b in briefs if b.get("alt_text")]
    if alt_texts:
        examples.append(f"Sample Alt Text: '{alt_texts[0]}'")
        avg_len = sum(len(a) for a in alt_texts) / len(alt_texts)
        if 20 <= avg_len <= 125:
            score += 2.0
            good.append("Image alt text is descriptive and properly sized for accessibility and SEO.")
        else:
            score += 1.0
            issues.append(f"Image alt text length ({int(avg_len)} chars avg) should be between 20–125 characters.")
            deductions.append("Alt text too short or overly long (-1 pt).")
    elif briefs:
        issues.append("Image briefs are missing descriptive alt text.")
        deductions.append("Image briefs lack alt text (-2 pts).")

    score = min(float(weight), round(score, 1))
    pct = round((score / weight) * 100, 1)

    return DimensionDetail(
        key="image_optimisation",
        name=DIMENSION_NAMES["image_optimisation"],
        weight=weight,
        score=score,
        percentage=pct,
        verdict=_verdict_from_pct(pct),
        summary=f"{len(briefs)} image brief(s) evaluated with {score}/{weight} points earned.",
        good_practices=good,
        issues=issues,
        examples=examples,
        deductions=deductions,
    )


def evaluate_content_quality_deterministic(
    content: str,
    weight: int = 15,
    primary_kw: str = "",
    secondary_kws: Optional[list[str]] = None,
    project_name: str = "",
) -> tuple[float, list[str], list[str], list[str], list[str]]:
    """Deterministic portion of content quality: length, banned words, AU spelling."""
    score = 0.0
    good: list[str] = []
    issues: list[str] = []
    examples: list[str] = []
    deductions: list[str] = []

    words = content.split()
    word_count = len(words)
    examples.append(f"Word count: {word_count} words")

    # 1. Word count (5 pts)
    if 800 <= word_count <= 1600:
        score += 5.0
        good.append(f"Word count ({word_count}) matches B2B technology case study depth standard (800–1,500 words).")
    elif 600 <= word_count < 800:
        score += 3.5
        issues.append(f"Word count ({word_count}) is somewhat brief — expand project challenge and technical solution.")
        deductions.append("Word count slightly brief (-1.5 pts).")
    elif 1600 < word_count <= 2200:
        score += 3.5
        good.append(f"In-depth case study ({word_count} words).")
    elif word_count < 600:
        score += 1.5
        issues.append(f"Word count ({word_count}) is too short for a credible B2B case study (minimum 800 words).")
        deductions.append("Word count significantly below standard (-3.5 pts).")
    else:
        score += 2.5
        issues.append(f"Word count ({word_count}) is excessively long — consider tightening.")
        deductions.append("Excessive word count (-2.5 pts).")

    # 2. Banned vocabulary checks (4 pts)
    # Whitelist terms that are explicitly part of approved primary/secondary keywords or project name
    whitelist_context = " ".join([
        _clean_str(primary_kw).lower(),
        " ".join(_clean_keyword_list(secondary_kws or [])).lower(),
        (project_name or "").lower(),
    ])

    lower = content.lower()
    found_banned = []
    for banned in BANNED_WORDS:
        # If the banned word is part of the approved target keyword phrase (e.g. 'ai-powered'), skip penalty
        if banned.lower() in whitelist_context:
            continue
        pattern = r"\b" + re.escape(banned) + r"\b"
        if re.search(pattern, lower):
            found_banned.append(banned)

    if not found_banned:
        score += 4.0
        good.append("Complies with Jaarvis brand guidelines: zero banned marketing buzzwords.")
    else:
        score += max(0.0, 4.0 - (len(found_banned) * 1.5))
        issues.append(f"Contains banned hype terms: {', '.join(repr(w) for w in found_banned[:4])}.")
        deductions.append(f"Banned buzzwords detected ({', '.join(found_banned[:3])}) (-{min(4.0, len(found_banned) * 1.5)} pts).")

    # 3. Australian English spelling (3 pts)
    found_us = []
    for us_word, au_word in AU_ENGLISH_PAIRS:
        pattern = r"\b" + re.escape(us_word) + r"\b"
        if re.search(pattern, lower):
            found_us.append(f"'{us_word}' → '{au_word}'")

    if not found_us:
        score += 3.0
        good.append("Consistently adheres to Australian English spelling standards.")
    else:
        score += max(0.5, 3.0 - (len(found_us) * 1.0))
        issues.append(f"US English spelling detected: {', '.join(found_us[:3])}.")
        deductions.append(f"US English spellings detected (-{min(2.5, len(found_us) * 1.0)} pts).")

    return score, good, issues, examples, deductions


def evaluate_trust_credibility_deterministic(
    content: str,
    weight: int = 10,
) -> tuple[float, list[str], list[str], list[str], list[str]]:
    """Deterministic portion of trust & credibility: metrics, unconfirmed claims."""
    score = 0.0
    good: list[str] = []
    issues: list[str] = []
    examples: list[str] = []
    deductions: list[str] = []

    # 1. Quantified results and metrics (5 pts)
    # Look for %, numbers with units (hours, days, $, ms, etc.)
    has_pct = bool(re.search(r"\b\d+%", content))
    has_numbers = bool(re.search(r"\b\d+(\.\d+)?\s*(x|times|hours|days|weeks|months|reduction|increase|improvement|savings)\b", content, re.I))

    if has_pct and has_numbers:
        score += 5.0
        good.append("Strong quantitative evidence: includes measurable percentages and operational metrics.")
    elif has_pct or has_numbers:
        score += 3.5
        good.append("Includes some quantifiable metrics.")
        issues.append("Strengthen outcomes by adding additional verified business metrics.")
    else:
        score += 1.0
        issues.append("Lacks concrete numerical evidence (percentages, operational hours saved, or efficiency gains).")
        deductions.append("No quantitative outcome metrics found (-4 pts).")

    # 2. Check for [CONFIRM] tags (3 pts)
    confirm_tags = re.findall(r"\[CONFIRM[^\]]*\]", content, re.IGNORECASE)
    if confirm_tags:
        examples.append(f"Unconfirmed claims flagged: {len(confirm_tags)}")
        issues.append(f"{len(confirm_tags)} unverified claim(s) flagged with [CONFIRM] — requires stakeholder sign-off.")
        deductions.append(f"Contains {len(confirm_tags)} unverified claim(s) marked [CONFIRM] (-1.5 pts).")
        score += 1.5
    else:
        score += 3.0
        good.append("All claims are verified with zero unconfirmed tags remaining.")

    # 3. Honest advice / Trade-offs mentioned (2 pts)
    lower = content.lower()
    trade_off_markers = ["honest advice", "trade-off", "tradeoff", "we advised", "alternative", "recommended against", "vendor-neutral"]
    if any(m in lower for m in trade_off_markers):
        score += 2.0
        good.append("Highlights genuine consultant trade-offs and vendor-neutral advice.")
    else:
        score += 1.0

    return score, good, issues, examples, deductions


# -----------------------------------------------------------------------------
# LLM Semantic Evaluator (Hybrid Layer)
# -----------------------------------------------------------------------------

async def run_llm_semantic_evaluation(
    content: str,
    title: str,
    meta_desc: str,
    primary_kw: str,
    secondary_kws: list[str],
    word_count: int = 0,
    full_mark_dimensions: Optional[list[str]] = None,
    deterministic_deductions: Optional[list[str]] = None,
) -> dict:
    """Run structured LLM analysis on search intent, depth, readability, and evidence quality."""
    schema = """
{
  "search_intent_score": 13.5,
  "search_intent_summary": "one-sentence assessment of search intent",
  "search_intent_good": ["point 1"],
  "search_intent_issues": ["point 1"],
  "content_quality_score": 2.5,
  "content_quality_summary": "one-sentence assessment of narrative flow and depth",
  "content_quality_good": ["point 1"],
  "content_quality_issues": ["point 1"],
  "trust_credibility_score": 1.5,
  "trust_credibility_summary": "one-sentence assessment of credibility",
  "trust_credibility_good": ["point 1"],
  "trust_credibility_issues": ["point 1"],
  "specific_examples": ["quote or concrete observation from draft"],
  "recommendations": [
    {
      "priority": "high",
      "dimension": "Search Intent & Content Relevance",
      "recommendation": "Clear instruction",
      "fix": "Specific text or placement adjustment",
      "example": "Where in the draft"
    }
  ]
}
"""

    full_marks_note = (
        f"- Dimensions ALREADY at 100% (DO NOT suggest changes to these): {', '.join(full_mark_dimensions)}\n"
        if full_mark_dimensions
        else ""
    )
    deductions_note = (
        f"- Deterministic deductions already detected: {'; '.join(deterministic_deductions)}\n"
        if deterministic_deductions
        else ""
    )
    length_rule = (
        f"- Current word count is {word_count} words (below the 800-word B2B standard). NEVER recommend condensing, shortening, trimming, or reducing sentence count.\n"
        if 0 < word_count < 800
        else ""
    )

    prompt = f"""You are a senior technical SEO auditor evaluating an unpublished Jaarvis Technologies B2B case study.
Evaluate the content strictly against traditional on-page SEO, commercial search intent, and editorial credibility.

Metadata:
- Title Tag: "{title}"
- Meta Description: "{meta_desc}"
- Primary Target Keyword: "{primary_kw}"
- Secondary Keywords: {secondary_kws}
- Draft Word Count: {word_count}

Deterministic Context:
{full_marks_note}{deductions_note}{length_rule}
Content:
\"\"\"
{content[:4000]}
\"\"\"

Evaluation instructions:
1. Search Intent & Content Relevance (Max 15 pts):
   - Does this satisfy commercial/transactional B2B search intent for technology buyers?
   - Is the problem-solution-outcome narrative clear and relevant to Australian enterprise buyers?
   - Score out of 15.0.

2. Content Quality & Readability (Qualitative modifier, Max 3.0 pts):
   - Assess readability, narrative flow, paragraph scannability, and plain language delivery.
   - Score out of 3.0.

3. Trust & Credibility (Qualitative modifier, Max 2.0 pts):
   - Assess authentic evidence, technical depth, and believable outcomes (no hyperbolic puffery).
   - Score out of 2.0.

4. Provide 2-4 prioritised, actionable semantic recommendations ONLY for dimensions that have not achieved full marks.
IMPORTANT CONSTRAINTS:
- Base all recommendations strictly on the content provided above.
- NEVER suggest fabricated client names, unstated customer quotes/testimonials, invented metrics/percentages, or new technologies not present in the draft.
- NEVER suggest changing dimensions already at 100% (such as SEO Title or Heading Structure when full marks are already awarded).
- NEVER suggest condensing or shortening the draft if word count is under 800 words.
- Recommendations must focus on semantic clarity, commercial search intent alignment, heading/body phrasing, or expanding existing verified details.
Be rigorous: do NOT award full marks automatically. Cite specific phrases or headings where relevant."""

    try:
        data = await structured_extraction(prompt, schema, temperature=0.1)
        return data if isinstance(data, dict) else {}
    except Exception as exc:
        logger.warning("LLM semantic SEO evaluation failed, falling back to deterministic baseline: %s", exc)
        return {}


def _build_deterministic_recommendations(
    dimension_map: dict[str, DimensionDetail],
    content: str,
    primary_kw: str,
    secondary_kws: list[str],
    word_count: int,
) -> list[tuple[float, TraditionalSEORecommendation]]:
    """Build actionable, deduction-driven recommendations ranked by recoverable points."""
    items: list[tuple[float, TraditionalSEORecommendation]] = []

    def _add(
        recoverable: float,
        priority: str,
        dimension: str,
        recommendation: str,
        fix: str,
        example: Optional[str] = None,
    ) -> None:
        items.append((
            recoverable,
            TraditionalSEORecommendation(
                priority=priority,
                dimension=dimension,
                recommendation=recommendation,
                fix=fix,
                example=example,
            ),
        ))

    # 1. SEO Title (only when deductions exist)
    dim_title = dimension_map["seo_title"]
    if dim_title.deductions:
        joined = " ".join(dim_title.deductions).lower()
        if "missing from title" in joined or "incomplete" in joined:
            _add(
                dim_title.weight - dim_title.score,
                "high",
                dim_title.name,
                f"Include the primary keyword '{primary_kw}' near the start of the SEO title tag.",
                f"Update the SEO title tag so '{primary_kw}' appears in the first 25 characters while staying within 50–65 characters.",
                dim_title.examples[0] if dim_title.examples else None,
            )
        if "short" in joined or "long" in joined:
            _add(
                dim_title.weight - dim_title.score,
                "medium",
                dim_title.name,
                dim_title.issues[0] if dim_title.issues else "Adjust SEO title tag length.",
                "Refine the SEO title tag to 50–65 characters so it displays cleanly in search results without truncation.",
                dim_title.examples[0] if dim_title.examples else None,
            )

    # 2. Meta Description (only when deductions exist)
    dim_meta = dimension_map["meta_description"]
    if dim_meta.deductions:
        joined = " ".join(dim_meta.deductions).lower()
        if "missing from meta" in joined:
            _add(
                2.5,
                "high",
                dim_meta.name,
                f"Include the primary keyword '{primary_kw}' in the meta description.",
                f"Rewrite the meta description (130–155 chars) to include '{primary_kw}' naturally alongside a verified business outcome.",
                dim_meta.examples[0] if dim_meta.examples else None,
            )
        if "short" in joined or "exceeds" in joined or "poor" in joined:
            _add(
                1.5,
                "medium",
                dim_meta.name,
                "Optimise meta description length to 130–155 characters.",
                "Adjust the meta description to 130–155 characters so the full summary appears in search snippets.",
                dim_meta.examples[0] if dim_meta.examples else None,
            )
        if "outcome" in joined:
            _add(
                1.5,
                "medium",
                dim_meta.name,
                "Add a concrete action or outcome verb to the meta description.",
                "Include measurable delivery phrasing (e.g. 'delivered', 'reduced', 'automated') within the meta description.",
                dim_meta.examples[0] if dim_meta.examples else None,
            )

    # 3. Keyword Optimisation
    dim_kw = dimension_map["keyword_optimisation"]
    if dim_kw.deductions or dim_kw.score < dim_kw.weight:
        kw_ex = dim_kw.examples[0] if dim_kw.examples else None
        for ded in dim_kw.deductions:
            dl = ded.lower()
            if "missing in h1" in dl or "incomplete primary keyword in h1" in dl:
                _add(
                    5.0 if "missing" in dl else 2.5,
                    "high",
                    dim_kw.name,
                    f"Include the primary keyword '{primary_kw}' in the top-level # H1 heading.",
                    f"Update the single # H1 heading so it naturally incorporates '{primary_kw}'.",
                    kw_ex,
                )
            elif "opening section" in dl:
                _add(
                    5.0,
                    "high",
                    dim_kw.name,
                    f"Introduce the primary keyword '{primary_kw}' in the opening narrative paragraph.",
                    f"Work '{primary_kw}' naturally into the first 1–2 sentences of the Executive Summary / opening paragraph.",
                    kw_ex,
                )
            elif "underrepresented" in dl or "slightly low" in dl or "completely absent" in dl:
                _add(
                    3.0,
                    "high" if "absent" in dl else "medium",
                    dim_kw.name,
                    f"Reinforce the primary keyword '{primary_kw}' naturally in the body sections.",
                    f"Include '{primary_kw}' 2–4 times total across the Business Challenge, Solution, and Results sections without forcing phrasing.",
                    kw_ex,
                )
            elif "overused" in dl or "exceeds safe threshold" in dl:
                _add(
                    3.0,
                    "high",
                    dim_kw.name,
                    f"Reduce keyword repetition for '{primary_kw}' to avoid keyword stuffing.",
                    f"Replace excess uses of '{primary_kw}' with natural descriptive synonyms so the exact phrase appears 2–5 times.",
                    kw_ex,
                )
            elif "secondary keywords" in dl:
                clean_sec = _clean_keyword_list(secondary_kws or [])
                missing_sec = [s for s in clean_sec if not _matches_kw(content, s)]
                sec_list = ", ".join(missing_sec) if missing_sec else ", ".join(clean_sec)
                _add(
                    1.5,
                    "medium",
                    dim_kw.name,
                    f"Incorporate missing secondary keywords into the draft: {sec_list}.",
                    f"Weave these secondary keywords naturally into the Business Challenge, Solution, or Technical Architecture sections without fabricating capabilities: {sec_list}.",
                    kw_ex,
                )

    # 4. Heading Structure
    dim_headings = dimension_map["heading_structure"]
    if dim_headings.deductions:
        _add(
            dim_headings.weight - dim_headings.score,
            "high" if dim_headings.score < dim_headings.weight * 0.6 else "medium",
            dim_headings.name,
            dim_headings.issues[0] if dim_headings.issues else "Fix heading hierarchy.",
            "Ensure exactly one # H1 heading at the top, followed by 3+ descriptive ## H2 sections (Challenge, Solution, Results) and nested ### H3 subheadings.",
            dim_headings.examples[0] if dim_headings.examples else None,
        )

    # 5. Content Quality (Deterministic)
    dim_cq = dimension_map["content_quality"]
    for ded in dim_cq.deductions:
        dl = ded.lower()
        if "word count" in dl and word_count < 800:
            _add(
                3.5 if word_count < 600 else 1.5,
                "high" if word_count < 600 else "medium",
                dim_cq.name,
                f"Expand draft depth from {word_count} words toward the 800-word B2B case study minimum.",
                "Expand the Business Challenge, Solution Architecture, and Implementation Workflow sections using ONLY verified facts already collected in the session—do not invent metrics, client names, or unstated technologies.",
                f"Current word count: {word_count} words (target: 800–1,500 words).",
            )
        elif "excessive word count" in dl:
            _add(
                2.5,
                "medium",
                dim_cq.name,
                f"Tighten draft length from {word_count} words to 800–1,600 words.",
                "Remove repetitive phrasing across sections while preserving all verified technical and outcome facts.",
                f"Current word count: {word_count} words.",
            )
        elif "banned buzzwords" in dl:
            _add(
                2.0,
                "high",
                dim_cq.name,
                "Remove banned marketing hype terms from the draft.",
                "Replace flagged buzzwords with calm, plain-spoken technical descriptions that comply with Jaarvis brand guidelines.",
            )
        elif "us english" in dl:
            _add(
                1.5,
                "medium",
                dim_cq.name,
                "Standardise spelling to Australian English.",
                "Convert US spellings (e.g. 'optimize', 'organization', 'centralized') to Australian English ('optimise', 'organisation', 'centralised').",
            )

    # 6. Internal Linking
    dim_links = dimension_map["internal_linking"]
    if dim_links.deductions:
        _add(
            dim_links.weight - dim_links.score,
            "medium",
            dim_links.name,
            "Add contextual internal links to relevant Jaarvis service pages.",
            "Embed 2–3 natural markdown links to relevant Jaarvis offerings (e.g. [AI solutions](/our-services/ai-solutions/) or [custom software development](/our-services/custom-software-development/)) inside the Solution section.",
            dim_links.examples[0] if dim_links.examples else None,
        )

    # 7. Image Optimisation
    dim_images = dimension_map["image_optimisation"]
    if dim_images.deductions:
        _add(
            dim_images.weight - dim_images.score,
            "medium",
            dim_images.name,
            dim_images.issues[0] if dim_images.issues else "Add visual asset briefs with descriptive alt text.",
            "Ensure at least 2 visual asset briefs are included with 20–125 character descriptive alt text.",
            dim_images.examples[0] if dim_images.examples else None,
        )

    # 8. Trust & Credibility (Deterministic)
    dim_tc = dimension_map["trust_credibility"]
    for ded in dim_tc.deductions:
        dl = ded.lower()
        if "confirm" in dl:
            _add(
                1.5,
                "medium",
                dim_tc.name,
                "Resolve unverified [CONFIRM] claim(s) or pending testimonial placeholders.",
                "Obtain stakeholder sign-off for the flagged [CONFIRM] item(s), or remove unconfirmed testimonial placeholder lines if no client quote is available—never fabricate a quote.",
            )
        elif "quantitative" in dl:
            _add(
                4.0,
                "high",
                dim_tc.name,
                "Add verified quantitative outcomes if available from the project.",
                "Include stakeholder-confirmed percentage or operational time-saving figures; leave unconfirmed items absent rather than estimating numbers.",
            )

    return items


def _is_llm_rec_valid(
    rec: dict,
    dimension_map: dict[str, DimensionDetail],
    word_count: int,
) -> bool:
    """Filter out LLM recommendations that target full-mark dimensions or contradict deterministic rules."""
    dim_label = str(rec.get("dimension", "")).lower()
    text_blob = f"{rec.get('recommendation', '')} {rec.get('fix', '')}".lower()

    # 1. Block recommendations targeting dimensions already at full marks (or no deductions)
    for d in dimension_map.values():
        if d.name.lower() in dim_label or d.key.replace("_", " ") in dim_label:
            if d.score >= d.weight:
                return False

    # Block title tag / meta description rewrites when those dimensions already earned max / no deductions
    if ("title tag" in text_blob or "seo title" in text_blob) and not dimension_map["seo_title"].deductions:
        return False
    if "meta description" in text_blob and not dimension_map["meta_description"].deductions:
        return False

    # 2. Block advice to condense/shorten text when word_count is already below 800
    if word_count < 800:
        condense_terms = ("condense", "shorten", "trim", "fewer sentences", "more concise", "reduce word count", "too long")
        if any(term in text_blob for term in condense_terms):
            return False

    return True


# -----------------------------------------------------------------------------
# Main Hybrid Evaluator Function
# -----------------------------------------------------------------------------

async def evaluate_traditional_seo(
    content: str,
    seo_metadata: Optional[dict] = None,
    primary_keyword: Optional[str] = None,
    secondary_keywords: Optional[list[str]] = None,
    image_briefs: Optional[list[dict]] = None,
) -> TraditionalSEOAssessment:
    """Evaluate an unpublished case study draft across all 9 traditional SEO dimensions.

    Returns deterministic scores, letter grade, good practices, issues, and prioritised fixes.
    """
    seo_meta = seo_metadata or {}
    title = seo_meta.get("title_tag", "")
    meta_desc = seo_meta.get("meta_description", "")
    primary_kw = _clean_str(primary_keyword or seo_meta.get("primary_keyword", ""))
    secondary_kws = _clean_keyword_list(secondary_keywords or seo_meta.get("secondary_keywords") or [])
    briefs = image_briefs or []
    word_count = len(content.split())

    # 1. Dimension 1: SEO Title (10 pts)
    dim_title = evaluate_seo_title(title, primary_kw, weight=DIMENSION_WEIGHTS["seo_title"])

    # 2. Dimension 2: Meta Description (10 pts)
    dim_meta = evaluate_meta_description(meta_desc, primary_kw, secondary_kws, weight=DIMENSION_WEIGHTS["meta_description"])

    # 3. Dimension 3: Keyword Optimisation (20 pts)
    dim_kw = evaluate_keyword_optimisation(content, title, primary_kw, secondary_kws, weight=DIMENSION_WEIGHTS["keyword_optimisation"])

    # 4. Dimension 4: Heading Structure (10 pts)
    dim_headings = evaluate_heading_structure(content, weight=DIMENSION_WEIGHTS["heading_structure"])

    # 5. Dimension 7: Internal Linking (5 pts)
    dim_links = evaluate_internal_linking(content, seo_meta, weight=DIMENSION_WEIGHTS["internal_linking"])

    # 6. Dimension 8: Image Optimisation (5 pts)
    dim_images = evaluate_image_optimisation(content, briefs, primary_kw, weight=DIMENSION_WEIGHTS["image_optimisation"])

    # 7. Content Quality Deterministic portion (base 12 pts)
    cq_base, cq_good, cq_issues, cq_examples, cq_deductions = evaluate_content_quality_deterministic(
        content, weight=12, primary_kw=primary_kw, secondary_kws=secondary_kws,
    )

    # 8. Trust & Credibility Deterministic portion (base 8 pts)
    tc_base, tc_good, tc_issues, tc_examples, tc_deductions = evaluate_trust_credibility_deterministic(
        content, weight=8
    )

    # Build deterministic context for the LLM so semantic suggestions don't contradict scores
    det_dims = [dim_title, dim_meta, dim_kw, dim_headings, dim_links, dim_images]
    full_mark_dims = [
        f"{d.name} ({d.score}/{d.weight})"
        for d in det_dims
        if d.score >= d.weight or not d.deductions
    ]
    det_deductions: list[str] = []
    for d in det_dims:
        det_deductions.extend(d.deductions)
    det_deductions.extend(cq_deductions)
    det_deductions.extend(tc_deductions)

    # 9. LLM Qualitative Evaluation for Intent (15 pts), CQ modifier (3 pts), TC modifier (2 pts)
    llm_res = await run_llm_semantic_evaluation(
        content=content,
        title=title,
        meta_desc=meta_desc,
        primary_kw=primary_kw,
        secondary_kws=secondary_kws,
        word_count=word_count,
        full_mark_dimensions=full_mark_dims,
        deterministic_deductions=det_deductions,
    )

    # Search Intent (15 pts)
    if llm_res.get("search_intent_score") is not None:
        intent_score = min(15.0, max(0.0, float(llm_res.get("search_intent_score", 10.0))))
        intent_good = llm_res.get("search_intent_good", ["Aligns with B2B commercial intent."])
        intent_issues = llm_res.get("search_intent_issues", [])
        intent_summary = llm_res.get("search_intent_summary", "Commercial search intent evaluated.")
    else:
        # Fallback if LLM unavailable
        has_challenge = "challenge" in content.lower() or "problem" in content.lower()
        has_solution = "solution" in content.lower() or "delivered" in content.lower()
        has_outcome = "result" in content.lower() or "outcome" in content.lower()
        intent_score = 10.5 if (has_challenge and has_solution and has_outcome) else 7.0
        intent_good = ["Case study includes problem, solution, and outcome framing."] if intent_score > 10 else []
        intent_issues = ["Ensure solution clearly demonstrates commercial value to prospective buyers."] if intent_score <= 10 else []
        intent_summary = "Evaluated against B2B commercial search intent criteria."

    intent_pct = round((intent_score / 15.0) * 100, 1)
    dim_intent = DimensionDetail(
        key="search_intent",
        name=DIMENSION_NAMES["search_intent"],
        weight=DIMENSION_WEIGHTS["search_intent"],
        score=round(intent_score, 1),
        percentage=intent_pct,
        verdict=_verdict_from_pct(intent_pct),
        summary=intent_summary,
        good_practices=intent_good,
        issues=intent_issues,
        examples=llm_res.get("specific_examples", []),
        deductions=[f"Intent alignment deductions (-{round(15.0 - intent_score, 1)} pts)."] if intent_score < 14 else [],
    )

    # Finalise Content Quality (15 pts = 12 deterministic + 3 LLM modifier)
    cq_modifier = float(llm_res.get("content_quality_score", 2.0)) if llm_res else 2.0
    cq_modifier = min(3.0, max(0.0, cq_modifier))
    cq_final = min(15.0, round(cq_base + cq_modifier, 1))
    cq_pct = round((cq_final / 15.0) * 100, 1)
    if llm_res.get("content_quality_good"):
        cq_good.extend(llm_res["content_quality_good"])
    if llm_res.get("content_quality_issues"):
        cq_issues.extend(llm_res["content_quality_issues"])

    dim_cq = DimensionDetail(
        key="content_quality",
        name=DIMENSION_NAMES["content_quality"],
        weight=DIMENSION_WEIGHTS["content_quality"],
        score=cq_final,
        percentage=cq_pct,
        verdict=_verdict_from_pct(cq_pct),
        summary=f"Content quality evaluated with {cq_final}/15 points earned.",
        good_practices=cq_good,
        issues=cq_issues,
        examples=cq_examples,
        deductions=cq_deductions,
    )

    # Finalise Trust & Credibility (10 pts = 8 deterministic + 2 LLM modifier)
    tc_modifier = float(llm_res.get("trust_credibility_score", 1.5)) if llm_res else 1.5
    tc_modifier = min(2.0, max(0.0, tc_modifier))
    tc_final = min(10.0, round(tc_base + tc_modifier, 1))
    tc_pct = round((tc_final / 10.0) * 100, 1)
    if llm_res.get("trust_credibility_good"):
        tc_good.extend(llm_res["trust_credibility_good"])
    if llm_res.get("trust_credibility_issues"):
        tc_issues.extend(llm_res["trust_credibility_issues"])

    dim_tc = DimensionDetail(
        key="trust_credibility",
        name=DIMENSION_NAMES["trust_credibility"],
        weight=DIMENSION_WEIGHTS["trust_credibility"],
        score=tc_final,
        percentage=tc_pct,
        verdict=_verdict_from_pct(tc_pct),
        summary=f"Trust and evidence evaluated with {tc_final}/10 points earned.",
        good_practices=tc_good,
        issues=tc_issues,
        examples=tc_examples,
        deductions=tc_deductions,
    )

    # Aggregate Dimensions
    dimension_map: dict[str, DimensionDetail] = {
        "seo_title": dim_title,
        "meta_description": dim_meta,
        "keyword_optimisation": dim_kw,
        "heading_structure": dim_headings,
        "search_intent": dim_intent,
        "content_quality": dim_cq,
        "internal_linking": dim_links,
        "image_optimisation": dim_images,
        "trust_credibility": dim_tc,
    }

    # Deterministic Overall Score (sum of all 9 dimensions, capped 0-100)
    raw_total = sum(d.score for d in dimension_map.values())
    total_score = int(min(100, max(0, round(raw_total))))
    grade = _calc_grade(total_score)

    # Collect good practices and issues
    all_good: list[str] = []
    all_issues: list[str] = []
    for d in dimension_map.values():
        all_good.extend(d.good_practices)
        all_issues.extend(d.issues)

    # Prioritised Recommendations (Deterministic-first, deduction-aligned)
    det_scored_recs = _build_deterministic_recommendations(
        dimension_map=dimension_map,
        content=content,
        primary_kw=primary_kw,
        secondary_kws=secondary_kws,
        word_count=word_count,
    )
    priority_order = {"high": 0, "medium": 1, "low": 2}
    det_scored_recs.sort(
        key=lambda pair: (priority_order.get(pair[1].priority.lower(), 1), -pair[0])
    )
    recs: list[TraditionalSEORecommendation] = [pair[1] for pair in det_scored_recs]
    seen_keys = {(r.dimension.lower(), r.recommendation[:60].lower()) for r in recs}

    # Merge valid, non-contradictory LLM semantic recommendations
    if llm_res.get("recommendations"):
        for r in llm_res["recommendations"]:
            if not isinstance(r, dict) or not r.get("recommendation"):
                continue
            if not _is_llm_rec_valid(r, dimension_map, word_count):
                continue
            dim_name = r.get("dimension", "Search Intent & Content Relevance")
            rec_text = r["recommendation"]
            key = (dim_name.lower(), rec_text[:60].lower())
            if key in seen_keys:
                continue
            seen_keys.add(key)
            recs.append(
                TraditionalSEORecommendation(
                    priority=r.get("priority", "medium"),
                    dimension=dim_name,
                    recommendation=rec_text,
                    fix=r.get("fix"),
                    example=r.get("example"),
                )
            )

    # Surface optional H2 placement advice only as low priority at the end if applicable
    for iss in dim_kw.issues:
        if iss.lower().startswith("optional optimization:"):
            recs.append(
                TraditionalSEORecommendation(
                    priority="low",
                    dimension=dim_kw.name,
                    recommendation=iss,
                    fix=f"If natural, weave '{primary_kw}' into one ## H2 subheading.",
                    example=dim_kw.examples[0] if dim_kw.examples else None,
                )
            )

    # Sort final recommendations by priority (high first, then medium, then low)
    recs.sort(key=lambda x: priority_order.get(x.priority.lower(), 1))

    return TraditionalSEOAssessment(
        overall_score=total_score,
        grade=grade,
        dimension_scores=dimension_map,
        good_practices=all_good,
        issues_requiring_attention=all_issues,
        prioritised_recommendations=recs,
        metadata={
            "word_count": len(content.split()),
            "title_length": len(title),
            "meta_length": len(meta_desc),
            "eval_engine": "hybrid_deterministic_semantic",
        },
        assessed_at=datetime.now(timezone.utc).isoformat(),
        primary_keyword=primary_kw or "Not Specified",
        secondary_keywords=secondary_kws,
        word_count=len(content.split()),
    )
