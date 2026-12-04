"""Tests for case study content validation."""

import pytest
from app.services.validation import (
    ValidationResult,
    validate_case_study,
    _check_banned_words,
    _check_australian_english,
    _check_confirm_tags,
    _check_seo_metadata,
    _check_heading_hierarchy,
    _check_keyword_density,
)


def _make_draft(content: str) -> dict:
    return {"content": content, "sections": {}}


def _make_seo(primary_kw: str = "custom software development", title: str = None, meta: str = None) -> dict:
    return {
        "primary_keyword": primary_kw,
        "title_tag": title or "Custom Software Melbourne | Jaarvis Case Study",
        "meta_description": meta or (
            "How Jaarvis Technologies helped a Melbourne logistics firm reduce "
            "manual order processing by 40%."
        ),
    }


# -----------------------------------------------------------------
# Banned words
# -----------------------------------------------------------------

def test_banned_word_cutting_edge():
    result = ValidationResult()
    _check_banned_words("We built a cutting-edge solution.", result)
    assert any("cutting-edge" in w for w in result.warnings)


def test_banned_word_seamless():
    result = ValidationResult()
    _check_banned_words("The seamless integration improved operations.", result)
    assert any("seamless" in w for w in result.warnings)


def test_no_banned_words_in_clean_text():
    result = ValidationResult()
    _check_banned_words("We built a custom logistics system for the client.", result)
    assert result.warnings == []


# -----------------------------------------------------------------
# Australian English
# -----------------------------------------------------------------

def test_us_spelling_realize():
    result = ValidationResult()
    _check_australian_english("The client wanted to realize cost savings.", result)
    assert any("realise" in w for w in result.warnings)


def test_us_spelling_optimize():
    result = ValidationResult()
    _check_australian_english("We helped optimize their workflow.", result)
    assert any("optimise" in w for w in result.warnings)


def test_au_spelling_no_warnings():
    result = ValidationResult()
    _check_australian_english("We helped optimise their workflow.", result)
    assert result.warnings == []


# -----------------------------------------------------------------
# CONFIRM tags
# -----------------------------------------------------------------

def test_confirm_tags_detected():
    result = ValidationResult()
    _check_confirm_tags("Revenue increased by 42% [CONFIRM] in the first quarter.", result)
    assert len(result.unconfirmed_claims) == 1
    assert result.warnings != []


def test_no_confirm_tags():
    result = ValidationResult()
    _check_confirm_tags("All metrics have been confirmed by the client.", result)
    assert result.unconfirmed_claims == []


# -----------------------------------------------------------------
# SEO metadata
# -----------------------------------------------------------------

def test_title_too_short():
    result = ValidationResult()
    _check_seo_metadata({"title_tag": "Short", "meta_description": "A" * 140, "primary_keyword": "kw"}, result)
    assert any("Title" in w for w in result.seo_issues)


def test_title_too_long():
    result = ValidationResult()
    _check_seo_metadata({"title_tag": "A" * 70, "meta_description": "A" * 140, "primary_keyword": "kw"}, result)
    assert any("Title" in w for w in result.seo_issues)


def test_meta_too_long():
    result = ValidationResult()
    _check_seo_metadata({"title_tag": "A" * 55, "meta_description": "A" * 160, "primary_keyword": "kw"}, result)
    assert any("Meta" in w for w in result.seo_issues)


def test_valid_seo_metadata():
    result = ValidationResult()
    _check_seo_metadata({
        "title_tag": "Custom Software Melbourne, Australia | Jaarvis Case Study",
        "meta_description": (
            "How Jaarvis Technologies helped a Melbourne logistics firm reduce manual "
            "order processing by 40 per cent with a custom software solution."
        ),
        "primary_keyword": "custom software melbourne",
    }, result)
    # Should have no SEO issues for valid lengths (title 57 chars, meta ~149 chars)
    assert len(result.seo_issues) == 0


# -----------------------------------------------------------------
# Heading hierarchy
# -----------------------------------------------------------------

def test_multiple_h1():
    result = ValidationResult()
    _check_heading_hierarchy("# Title\n\n# Another Title", result)
    assert any("H1" in w for w in result.warnings)


def test_single_h1():
    result = ValidationResult()
    _check_heading_hierarchy("# Title\n\n## Section\n\n### Sub", result)
    assert not any("H1" in w and "Multiple" in w for w in result.warnings)


# -----------------------------------------------------------------
# Keyword density
# -----------------------------------------------------------------

def test_keyword_stuffing_detected():
    result = ValidationResult()
    # 10 occurrences of a 2-word keyword in 100 total words = 20% density
    text = ("custom software " * 10) + ("other words " * 40)
    _check_keyword_density(text, "custom software", result)
    assert any("density" in w for w in result.warnings)


def test_acceptable_keyword_density():
    result = ValidationResult()
    # 2 occurrences in 200 words = 1% density
    text = "custom software " + ("other content words " * 99)
    _check_keyword_density(text, "custom software", result)
    assert not any("density" in w for w in result.warnings)


# -----------------------------------------------------------------
# Full validation integration
# -----------------------------------------------------------------

def test_full_validation_clean_draft():
    draft = _make_draft(
        "# Custom Software Delivery | Jaarvis Case Study\n\n"
        "## Executive Summary\n\n"
        "Jaarvis Technologies helped Melbourne Logistics Co reduce manual order entry by 40% [CONFIRM].\n\n"
        "## The Challenge\n\n"
        "The client managed all logistics operations through spreadsheets.\n\n"
        "## The Solution\n\n"
        "Jaarvis built a custom Python and PostgreSQL system.\n\n"
        "## Results\n\n"
        "Order processing improved significantly. The team reported faster turnaround times.\n\n"
        "## Next Steps\n\n"
        "Have a similar problem to solve? Talk to us."
        + " Logistics automation." * 50  # Pad to 800+ words
    )
    seo = _make_seo(
        primary_kw="custom software melbourne",
        title="Custom Software Melbourne | Jaarvis Case Study",
        meta="How Jaarvis helped a Melbourne logistics firm build custom software and reduce manual processing.",
    )
    result = validate_case_study(draft, seo)
    # Should have no errors; may have some warnings
    assert result.errors == []


def test_validation_with_project_data_flags_omitted_metric_and_allows_confirmed_roi():
    """Validation warns on omitted project_data metrics without false-flagging confirmed ROI."""
    draft = _make_draft(
        "# Custom Software Delivery | Jaarvis Case Study\n\n"
        "## Executive Summary\n\n"
        "Jaarvis Technologies helped Melbourne Logistics Co deliver 4X ROI across operations.\n\n"
        "## The Challenge\n\n"
        "The client managed all logistics operations through spreadsheets.\n\n"
        "## The Solution\n\n"
        "Jaarvis built a custom Python and PostgreSQL system.\n\n"
        "## Results\n\n"
        "The client achieved 4X ROI and faster turnaround times.\n\n"
        "## Next Steps\n\n"
        "Have a similar problem to solve? Talk to us."
        + " Logistics automation." * 50
    )
    seo = _make_seo(
        primary_kw="custom software melbourne",
        title="Custom Software Melbourne | Jaarvis Case Study",
        meta="How Jaarvis helped a Melbourne logistics firm build custom software and deliver 4X ROI.",
    )
    project_data = {
        "results_quantitative": "36% cost reduction and 4X ROI",
        "_evidence": {"results_quantitative": "user_confirmed"},
    }
    result = validate_case_study(draft, seo, project_data=project_data)
    assert any("36%" in w for w in result.warnings)
    assert not any("[CONFIRM]" in w and "4X" in w for w in result.warnings)


def test_sparse_project_accepts_400_to_600_word_draft_without_warning():
    """Sparse project inputs validate a crisp 450-word draft cleanly without an 800-word warning."""
    from app.services.validation import classify_input_depth

    sparse_project = {
        "business_challenge": "Manual spreadsheets.",
        "solution_description": "Automated portal.",
        "results_quantitative": None,
        "results_qualitative": "Improved efficiency.",
    }
    assert classify_input_depth(sparse_project) == "sparse"

    draft = _make_draft(
        "# Custom Software Delivery | Jaarvis Case Study\n\n"
        "## Executive Summary\n\n"
        "Jaarvis Technologies helped the client replace manual spreadsheets with custom software delivery.\n\n"
        + ("Logistics operations improved cleanly. " * 110)
    )
    seo = _make_seo(
        primary_kw="custom software delivery",
        title="Custom Software Delivery | Jaarvis Case Study",
        meta="How Jaarvis helped an Australian logistics firm replace manual spreadsheets with an automated custom software portal for operations.",
    )
    result = validate_case_study(draft, seo, project_data=sparse_project)
    assert not any("word count" in w.lower() for w in result.warnings)


def test_collect_keyword_grounding_issues_flags_missing_body_and_subheadings():
    """Deterministic keyword check flags missing secondary keywords and missing keyword subheadings."""
    from app.services.validation import collect_keyword_grounding_issues

    draft = (
        "# AI Customer Support Automation | Jaarvis Case Study\n\n"
        "## Executive Summary\n\n"
        "Jaarvis built AI Customer Support Automation for a SaaS company.\n\n"
        "## The Challenge\n\n"
        "Manual workflows slowed response times."
    )
    seo_meta = {
        "primary_keyword": "AI Customer Support Automation",
        "secondary_keywords": ["AI Solutions Australia"],
    }
    issues = collect_keyword_grounding_issues(draft, seo_meta)
    assert any("body text" in i for i in issues)
    assert any("AI Solutions Australia" in i for i in issues)
    assert any("subheading" in i.lower() for i in issues)

    fixed_draft = (
        "# AI Customer Support Automation | Jaarvis Case Study\n\n"
        "## Executive Summary\n\n"
        "Jaarvis built AI Customer Support Automation for a SaaS company.\n\n"
        "## The Solution: AI Solutions Australia\n\n"
        "Using AI Customer Support Automation from AI Solutions Australia streamlined support."
    )
    assert collect_keyword_grounding_issues(fixed_draft, seo_meta) == []
