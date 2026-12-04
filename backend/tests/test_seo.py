"""Tests for SEO metadata generation and keyword logic."""

import pytest
from app.services.seo.seo_service import (
    generate_seo_metadata,
    _suggest_internal_links,
    _generate_schema,
)
from app.services.interview_state import default_project_data, InterviewStateManager


def _make_project(**kwargs):
    data = default_project_data()
    for k, v in kwargs.items():
        InterviewStateManager.set_field(data, k, v)
    return data


# -----------------------------------------------------------------
# SEO metadata generation
# -----------------------------------------------------------------

def test_title_tag_length():
    project = _make_project(client_name="Test Client", client_industry="Logistics")
    seo_config = {"primary_keyword": "logistics software development"}
    meta = generate_seo_metadata(project, seo_config)
    assert len(meta["title_tag"]) <= 65
    assert len(meta["title_tag"]) >= 10


def test_title_tag_includes_jaarvis():
    project = _make_project(client_name="Acme")
    meta = generate_seo_metadata(project, {})
    assert "Jaarvis" in meta["title_tag"]


def test_meta_description_length():
    project = _make_project(
        client_name="Acme",
        results_quantitative="40% reduction in processing time",
    )
    meta = generate_seo_metadata(project, {"primary_keyword": "erp implementation"})
    assert len(meta["meta_description"]) <= 155


def test_url_slug_format():
    project = _make_project()
    meta = generate_seo_metadata(project, {"primary_keyword": "custom software melbourne"})
    assert meta["url_slug"].startswith("/case-study/")
    assert " " not in meta["url_slug"]
    assert meta["url_slug"].endswith("/")


def test_url_slug_no_uppercase():
    project = _make_project()
    meta = generate_seo_metadata(project, {"primary_keyword": "Custom Software Melbourne"})
    assert meta["url_slug"] == meta["url_slug"].lower()


def test_canonical_url_format():
    project = _make_project()
    meta = generate_seo_metadata(project, {"primary_keyword": "erp implementation"})
    assert meta["canonical_url"].startswith("https://jaarvis.com.au/case-study/")


def test_internal_links_at_least_one():
    project = _make_project(solution_description="custom software system", tech_stack="Python")
    links = _suggest_internal_links(project)
    assert len(links) >= 1


def test_internal_links_max_four():
    project = _make_project(
        solution_description="custom software erp crm ai system",
        tech_stack="Python SAP",
    )
    links = _suggest_internal_links(project)
    assert len(links) <= 4


def test_schema_has_required_fields():
    schema = _generate_schema("Test Title | Jaarvis Case Study", "Test meta description.", "erp")
    assert schema["@context"] == "https://schema.org"
    assert schema["@type"] == "TechArticle"
    assert schema["author"]["name"] == "Jaarvis Technologies"
    assert schema["publisher"]["name"] == "Jaarvis Technologies"


# -----------------------------------------------------------------
# Keyword source labelling
# -----------------------------------------------------------------

def test_no_keyword_planner_fabrication():
    """The SEO service must never return fabricated volume or difficulty data."""
    project = _make_project(client_industry="Logistics")
    seo_config = {}
    meta = generate_seo_metadata(project, seo_config)
    # Ensure no search volume or CPC keys in the output
    for key in ["search_volume", "volume", "cpc", "difficulty", "competition"]:
        assert key not in meta


# -----------------------------------------------------------------
# Clean string & formatting tests (no arrays, complete text)
# -----------------------------------------------------------------

def test_seo_metadata_clean_strings_no_array_brackets():
    """Ensure array-like inputs are cleaned to pure strings without brackets or quotes."""
    project = _make_project(
        client_name="an Australian construction and real estate developer",
        client_industry="Construction",
        project_name="AI-Powered Tender Management System",
        results_quantitative="65–75% reduction in customer material selection time; 50% reduction in back-and-forth interactions",
        seo_keywords="['AI-powered tender management system', 'AI tender management software']",
    )
    seo_config = {"primary_keyword": "['AI-powered tender management system'"}
    meta = generate_seo_metadata(project, seo_config)

    # Check clean primary keyword
    assert meta["primary_keyword"] == "AI-powered tender management system"
    assert "[" not in meta["primary_keyword"] and "]" not in meta["primary_keyword"]
    assert "'" not in meta["primary_keyword"]

    # Check title_tag
    assert not meta["title_tag"].startswith("[")
    assert "['" not in meta["title_tag"]
    assert 50 <= len(meta["title_tag"]) <= 65
    assert "Jaarvis" in meta["title_tag"]

    # Check meta_description
    assert not meta["meta_description"].startswith("[")
    assert "['" not in meta["meta_description"]
    assert 130 <= len(meta["meta_description"]) <= 155
    assert meta["meta_description"].endswith(".")
    # Ensure words are not truncated mid-word
    assert not meta["meta_description"].endswith("reduc.")
    assert not meta["meta_description"].endswith("deliv.")


def test_meta_description_no_word_truncation_across_cases():
    """Ensure meta description respects 130–155 chars without cutting words or sentences."""
    cases = [
        ("custom CRM development Australia", "a Melbourne investment group", "40% cost reduction"),
        ("ai customer support automation", "Australian SaaS Technology Provider", "40% reduction in query response time"),
        ("CRM", "Acme", "reduced manual order processing"),
        ("", "Amity Group", "Admin team reduced from 8 to 2"),
    ]
    for kw, client, metric in cases:
        project = _make_project(client_name=client, results_quantitative=metric)
        meta = generate_seo_metadata(project, {"primary_keyword": kw} if kw else {})
        desc = meta["meta_description"]
        assert 130 <= len(desc) <= 155, f"Length {len(desc)} out of bounds for kw={kw}"
        assert desc.endswith("."), f"Description does not end with period: {desc}"
        # Ensure no trailing punctuation like comma-period or cut words
        assert ",." not in desc
        assert ".." not in desc


def test_internal_links_natural_anchors_word_boundaries_and_cap():
    """Internal links use clean anchors, avoid substring matches like 'email' -> 'ai', and cap at 2."""
    non_ai_project = _make_project(
        solution_description="Custom software platform handling email workflows and detail views.",
        tech_stack="Python",
    )
    links = _suggest_internal_links(non_ai_project)
    assert len(links) >= 1
    assert len(links) <= 2
    assert all(link["path"] != "/our-services/ai-solutions/" for link in links)
    assert all(link["anchor"] == "custom software development" for link in links)

    ai_erp_project = _make_project(
        solution_description="Custom software with AI reporting and ERP integration.",
        tech_stack="Custom software, AI, ERP",
    )
    links2 = _suggest_internal_links(ai_erp_project)
    assert len(links2) == 2
    anchors = [l["anchor"] for l in links2]
    assert "Ai" not in anchors
    assert "Erp" not in anchors


def test_clean_keyword_list_strips_leading_conjunctions():
    from app.services.seo.seo_service import _clean_keyword_list

    raw = "Custom Logistics Software Development, Logistics Workflow Automation, and Custom Software Development Australia"
    cleaned = _clean_keyword_list(raw)
    assert cleaned == [
        "Custom Logistics Software Development",
        "Logistics Workflow Automation",
        "Custom Software Development Australia",
    ]


def test_metadata_preserves_acronyms_and_uses_qualitative_outcomes():
    """Fallback metadata preserves uppercase acronyms (AI, SaaS) and includes qualitative outcomes."""
    project = _make_project(
        client_name="an Australian SaaS company",
        client_industry="Software and technology",
        results_qualitative="faster response times and reduced manual workload",
    )
    meta = generate_seo_metadata(
        project,
        {
            "primary_keyword": "ai-powered customer support",
            "secondary_keywords": ["AI solutions Australia"],
        },
    )
    assert "AI-Powered" in meta["title_tag"]
    assert "Ai-Powered" not in meta["title_tag"]
    assert "AI-powered" in meta["meta_description"] or "AI solutions" in meta["meta_description"]
    assert 50 <= len(meta["title_tag"]) <= 65
    assert 130 <= len(meta["meta_description"]) <= 155


@pytest.mark.asyncio
async def test_generate_seo_metadata_smart_accepts_valid_llm_output_and_guards_bad_output():
    """Smart SEO metadata accepts compliant LLM title/meta and falls back when constraints fail."""
    from unittest.mock import AsyncMock, patch
    from app.services.seo.seo_service import generate_seo_metadata_smart

    project = _make_project(
        client_name="an Australian SaaS company",
        client_industry="Software",
        results_qualitative="improved support team efficiency",
    )
    seo_cfg = {
        "primary_keyword": "AI Customer Support Automation",
        "secondary_keywords": ["AI Solutions Australia"],
    }

    valid_title = "AI Customer Support Automation for AU SaaS | Jaarvis"
    valid_meta = (
        "How Jaarvis delivered AI customer support automation and AI Solutions Australia "
        "to improve team efficiency for an Australian SaaS company."
    )
    assert 50 <= len(valid_title) <= 65
    assert 130 <= len(valid_meta) <= 155

    with patch(
        "app.services.llm_client.structured_extraction",
        new_callable=AsyncMock,
        return_value={"title_tag": valid_title, "meta_description": valid_meta},
    ):
        smart = await generate_seo_metadata_smart(project, seo_cfg)

    assert smart["title_tag"] == valid_title
    assert smart["meta_description"] == valid_meta
    assert smart["schema_markup"]["headline"] == valid_title

    with patch(
        "app.services.llm_client.structured_extraction",
        new_callable=AsyncMock,
        return_value={"title_tag": "Too short", "meta_description": "Missing keyword and short."},
    ):
        fallback = await generate_seo_metadata_smart(project, seo_cfg)

    assert 50 <= len(fallback["title_tag"]) <= 65
    assert "Jaarvis" in fallback["title_tag"]
    assert 130 <= len(fallback["meta_description"]) <= 155

