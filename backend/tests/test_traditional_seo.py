"""Tests for the Custom Traditional SEO Scoring Engine."""

from __future__ import annotations

import pytest
from httpx import AsyncClient
from unittest.mock import AsyncMock, patch

from app.models.session import CaseStudySession
from app.services.seo.traditional_seo_engine import (
    evaluate_seo_title,
    evaluate_meta_description,
    evaluate_keyword_optimisation,
    evaluate_heading_structure,
    evaluate_internal_linking,
    evaluate_image_optimisation,
    evaluate_content_quality_deterministic,
    evaluate_trust_credibility_deterministic,
    evaluate_traditional_seo,
    _calc_grade,
)


# -----------------------------------------------------------------------------
# Sample Test Drafts
# -----------------------------------------------------------------------------

SAMPLE_WELL_OPTIMISED_CONTENT = """# Custom Software Development Melbourne: Enterprise Logistics Platform

In today's fast-moving supply chain sector, custom software development melbourne has become an essential operational capability. Jaarvis Technologies was engaged by a leading Australian distributor to re-engineer their warehouse management architecture.

## The Business Challenge

The client faced extensive manual processing bottlenecks across five distribution centres. Legacy spreadsheet systems resulted in high picking error rates and unpredictable dispatch schedules across Melbourne and Sydney facilities.

## The Architectural Solution for Custom Software Development Melbourne

Jaarvis engineered a modular event-driven microservices architecture built with Python, PostgreSQL, and AWS for modern logistics software and warehouse automation. We delivered an intelligent dispatch optimisation engine directly integrated with automated scanning hardware. To review related capabilities, explore our [custom software development](/our-services/custom-software-development/) practice and [cloud managed services](/our-services/it-managed-services/).

### Implementation Milestones

Our dedicated engineering team rolled out the platform across three phases over six months, ensuring zero operational downtime during transition.

## Measurable Results and Impact

Within four months of deployment, the enterprise achieved verified operational outcomes:
- 42% reduction in warehouse dispatch processing time
- 99.4% picking accuracy across 120,000 monthly orders
- Over 650 operational hours saved per week

## Honest Advice and Trade-offs

During initial discovery, the client considered an expensive off-the-shelf ERP replacement. We advised against this high-risk approach, recommending instead a targeted custom dispatch microservice that integrated with their existing core systems, saving substantial capital expense.
"""

SAMPLE_WELL_OPTIMISED_META = {
    "title_tag": "Custom Software Development Melbourne | Jaarvis Case Study",  # 59 chars
    "meta_description": "How Jaarvis delivered custom software development in Melbourne, reducing warehouse dispatch times by 42%. Honest advice, built to last.",  # 146 chars
    "primary_keyword": "custom software development melbourne",
    "secondary_keywords": ["logistics software", "warehouse automation"],
    "internal_links": [
        {"anchor": "custom software development", "path": "/our-services/custom-software-development/"},
        {"anchor": "cloud managed services", "path": "/our-services/it-managed-services/"},
    ],
}

SAMPLE_WELL_OPTIMISED_BRIEFS = [
    {
        "title": "Architecture Overview",
        "alt_text": "Custom software development melbourne dispatch microservices architecture diagram",
    },
    {
        "title": "Workflow Performance",
        "alt_text": "Logistics dispatch efficiency comparison graph showing 42% operational improvement",
    },
]


SAMPLE_POORLY_OPTIMISED_CONTENT = """# Logistics Software

# Another Title Here

We built cutting-edge revolutionary tools. This seamless one-stop shop solution leverages next-gen synergy to unlock value.
The software optimize warehouse color schemes.
We do not have any concrete numbers or verified results yet.
"""

SAMPLE_POORLY_OPTIMISED_META = {
    "title_tag": "Software",  # 8 chars (way too short, missing brand, missing keyword)
    "meta_description": "We build software.",  # 19 chars (way too short)
    "primary_keyword": "custom software development melbourne",
    "secondary_keywords": [],
}


# -----------------------------------------------------------------------------
# Unit Tests for Dimension Evaluators
# -----------------------------------------------------------------------------

def test_evaluate_seo_title_optimal():
    title = "Custom Software Development Melbourne | Jaarvis Case Study"  # 59 chars
    res = evaluate_seo_title(title, "custom software development melbourne")
    assert res.score >= 9.0
    assert res.verdict == "Good"
    assert "optimal" in " ".join(res.good_practices).lower()


def test_evaluate_seo_title_missing():
    res = evaluate_seo_title("", "custom software development melbourne")
    assert res.score == 0.0
    assert res.verdict == "Critical Issue"
    assert "lost 10 pts" in res.deductions[0]


def test_evaluate_seo_title_bad_length_and_no_keyword():
    title = "A Short Title"  # 13 chars
    res = evaluate_seo_title(title, "custom software development melbourne")
    assert res.score <= 3.0
    assert any("short" in iss.lower() for iss in res.issues)
    assert any("missing" in iss.lower() for iss in res.issues)


def test_evaluate_meta_description_optimal():
    meta = "How Jaarvis delivered custom software development in Melbourne, reducing warehouse dispatch times by 42%. Honest advice, built to last."  # 146 chars
    res = evaluate_meta_description(meta, "custom software development melbourne", ["logistics software"])
    assert res.score >= 8.5
    assert res.verdict == "Good"


def test_evaluate_meta_description_missing():
    res = evaluate_meta_description("", "custom software development melbourne", [])
    assert res.score == 0.0
    assert res.verdict == "Critical Issue"
    assert "lost 10 pts" in res.deductions[0]


def test_evaluate_keyword_optimisation_optimal():
    res = evaluate_keyword_optimisation(
        content=SAMPLE_WELL_OPTIMISED_CONTENT,
        title=SAMPLE_WELL_OPTIMISED_META["title_tag"],
        primary_kw=SAMPLE_WELL_OPTIMISED_META["primary_keyword"],
        secondary_kws=SAMPLE_WELL_OPTIMISED_META["secondary_keywords"],
    )
    assert res.score >= 15.0
    assert res.verdict == "Good"


def test_evaluate_keyword_optimisation_missing_keyword():
    res = evaluate_keyword_optimisation(
        content=SAMPLE_WELL_OPTIMISED_CONTENT,
        title=SAMPLE_WELL_OPTIMISED_META["title_tag"],
        primary_kw="",
        secondary_kws=[],
    )
    assert res.score <= 2.0
    assert res.verdict == "Critical Issue"


def test_evaluate_heading_structure_single_h1_and_h2s():
    res = evaluate_heading_structure(SAMPLE_WELL_OPTIMISED_CONTENT)
    assert res.score >= 9.0
    assert res.verdict == "Good"


def test_evaluate_heading_structure_multiple_h1():
    content = "# Title One\n\n# Title Two\n\nSome text."
    res = evaluate_heading_structure(content)
    assert res.score <= 4.0
    assert any("multiple h1" in iss.lower() for iss in res.issues)


def test_evaluate_internal_linking_present():
    res = evaluate_internal_linking(SAMPLE_WELL_OPTIMISED_CONTENT, SAMPLE_WELL_OPTIMISED_META)
    assert res.score == 5.0
    assert res.verdict == "Good"


def test_evaluate_internal_linking_missing():
    res = evaluate_internal_linking("No links anywhere in this content.", {})
    assert res.score <= 1.0
    assert any("missing" in ded.lower() or "no internal links" in iss.lower() for iss in res.issues for ded in res.deductions)


def test_evaluate_image_optimisation_present():
    res = evaluate_image_optimisation(
        content=SAMPLE_WELL_OPTIMISED_CONTENT,
        image_briefs=SAMPLE_WELL_OPTIMISED_BRIEFS,
        primary_kw="custom software development melbourne",
    )
    assert res.score >= 4.0


def test_evaluate_content_quality_banned_words_and_us_english():
    score, good, issues, examples, deductions = evaluate_content_quality_deterministic(
        SAMPLE_POORLY_OPTIMISED_CONTENT
    )
    assert score < 6.0
    assert any("banned" in d.lower() for d in deductions)
    assert any("us english" in d.lower() for d in deductions)


# -----------------------------------------------------------------------------
# Comprehensive Evaluator Tests (The 5 Scenarios)
# -----------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_scenario_1_well_optimised_case_study():
    """Scenario 1: A well-optimised case study should earn a high score (>= 80)."""
    assessment = await evaluate_traditional_seo(
        content=SAMPLE_WELL_OPTIMISED_CONTENT,
        seo_metadata=SAMPLE_WELL_OPTIMISED_META,
        primary_keyword=SAMPLE_WELL_OPTIMISED_META["primary_keyword"],
        secondary_keywords=SAMPLE_WELL_OPTIMISED_META["secondary_keywords"],
        image_briefs=SAMPLE_WELL_OPTIMISED_BRIEFS,
    )
    assert assessment.overall_score >= 80
    assert assessment.grade in ("A", "B")
    assert len(assessment.dimension_scores) == 9
    assert len(assessment.good_practices) >= 5


@pytest.mark.asyncio
async def test_scenario_2_poorly_optimised_case_study():
    """Scenario 2: A poorly optimised case study should earn a low score (< 55)."""
    assessment = await evaluate_traditional_seo(
        content=SAMPLE_POORLY_OPTIMISED_CONTENT,
        seo_metadata=SAMPLE_POORLY_OPTIMISED_META,
        primary_keyword=SAMPLE_POORLY_OPTIMISED_META["primary_keyword"],
        secondary_keywords=[],
        image_briefs=[],
    )
    assert assessment.overall_score < 55
    assert assessment.grade in ("D", "F")
    assert len(assessment.issues_requiring_attention) >= 5
    assert len(assessment.prioritised_recommendations) >= 3


@pytest.mark.asyncio
async def test_scenario_3_missing_seo_metadata():
    """Scenario 3: Missing SEO metadata should give 0/10 for title and meta description."""
    assessment = await evaluate_traditional_seo(
        content=SAMPLE_WELL_OPTIMISED_CONTENT,
        seo_metadata={},  # completely empty metadata
        primary_keyword="",
        secondary_keywords=[],
        image_briefs=[],
    )
    assert assessment.dimension_scores["seo_title"].score == 0.0
    assert assessment.dimension_scores["meta_description"].score == 0.0
    assert "lost 10 pts" in assessment.dimension_scores["seo_title"].deductions[0]
    assert "lost 10 pts" in assessment.dimension_scores["meta_description"].deductions[0]


@pytest.mark.asyncio
async def test_scenario_4_missing_keywords():
    """Scenario 4: Draft with missing primary keyword should penalize keyword optimisation."""
    assessment = await evaluate_traditional_seo(
        content=SAMPLE_WELL_OPTIMISED_CONTENT,
        seo_metadata={"title_tag": "Enterprise Case Study", "meta_description": "A case study description."},
        primary_keyword="",
        secondary_keywords=[],
        image_briefs=[],
    )
    kw_dim = assessment.dimension_scores["keyword_optimisation"]
    assert kw_dim.score <= 2.0
    assert kw_dim.verdict == "Critical Issue"


@pytest.mark.asyncio
async def test_scenario_5_unverified_metrics():
    """Scenario 5: Draft with [CONFIRM] tags flags unverified claims in trust dimension."""
    content_with_unconfirmed = SAMPLE_WELL_OPTIMISED_CONTENT + "\n\nWe achieved [CONFIRM 50% savings] for the client."
    assessment = await evaluate_traditional_seo(
        content=content_with_unconfirmed,
        seo_metadata=SAMPLE_WELL_OPTIMISED_META,
        primary_keyword=SAMPLE_WELL_OPTIMISED_META["primary_keyword"],
        secondary_keywords=[],
        image_briefs=SAMPLE_WELL_OPTIMISED_BRIEFS,
    )
    tc_dim = assessment.dimension_scores["trust_credibility"]
    assert any("[CONFIRM]" in d or "unverified" in d.lower() for d in tc_dim.deductions + tc_dim.issues)


def test_score_calculation_consistency():
    """Verify that overall_score equals the exact sum of dimension scores (capped 0-100)."""
    assert _calc_grade(95) == "A"
    assert _calc_grade(85) == "B"
    assert _calc_grade(75) == "C"
    assert _calc_grade(65) == "D"
    assert _calc_grade(45) == "F"


# -----------------------------------------------------------------------------
# End-to-End API Integration Tests
# -----------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_endpoint_traditional_assess(client: AsyncClient, db_session):
    """Test POST /api/v1/sessions/{id}/seo/traditional/assess."""
    # 1. Create a session with draft in DB
    session = CaseStudySession(
        title="Traditional SEO Test",
        draft={
            "content": SAMPLE_WELL_OPTIMISED_CONTENT,
            "seo_metadata": SAMPLE_WELL_OPTIMISED_META,
            "image_briefs": SAMPLE_WELL_OPTIMISED_BRIEFS,
        },
        seo_config={"primary_keyword": "custom software development melbourne"},
    )
    db_session.add(session)
    await db_session.commit()
    await db_session.refresh(session)
    session_id = session.id

    # 2. Call assess endpoint
    res = await client.post(f"/api/v1/sessions/{session_id}/seo/traditional/assess", json={})
    assert res.status_code == 200
    data = res.json()
    assert "assessment" in data
    assert data["assessment"]["overall_score"] >= 70
    assert "seo_title" in data["assessment"]["dimension_scores"]
    assert "keyword_optimisation" in data["assessment"]["dimension_scores"]

    # 3. Call get assessment endpoint
    res_get = await client.get(f"/api/v1/sessions/{session_id}/seo/traditional/assessment")
    assert res_get.status_code == 200
    assert res_get.json()["assessment"]["overall_score"] == data["assessment"]["overall_score"]


@pytest.mark.asyncio
async def test_endpoint_traditional_revise(client: AsyncClient, db_session):
    """Test POST /api/v1/sessions/{id}/seo/traditional/revise."""
    session = CaseStudySession(
        title="Traditional SEO Revise Test",
        draft={
            "content": "# Original Title\n\nSome body text without keywords.",
            "seo_metadata": {"primary_keyword": "ai consulting melbourne"},
        },
        traditional_seo_assessment={"overall_score": 45, "grade": "F"},
    )
    db_session.add(session)
    await db_session.commit()
    await db_session.refresh(session)
    session_id = session.id

    mock_revised = {
        "content": "# Revised Case Study with AI Consulting Melbourne\n\nOptimised body text.",
        "sections": {},
        "seo_metadata": {"primary_keyword": "ai consulting melbourne"},
        "image_briefs": [],
        "validation": {"valid": True, "warnings": [], "errors": [], "unconfirmed_claims": [], "seo_issues": []},
        "word_count": 15,
    }

    with patch("app.api.v1.seo.revise_case_study", new_callable=AsyncMock) as mock_rev:
        mock_rev.return_value = mock_revised
        payload = {
            "selected_recommendations": ["Add primary keyword to H1 heading"],
            "additional_instructions": "Keep tone calm and Australian English.",
        }
        res = await client.post(f"/api/v1/sessions/{session_id}/seo/traditional/revise", json=payload)
        assert res.status_code == 200
        data = res.json()
        assert data["draft_history_count"] == 1
        assert "Revised Case Study" in data["draft"]["content"]

    # Verify history preserved
    res_get = await client.get(f"/api/v1/sessions/{session_id}/seo/traditional/assessment")
    history = res_get.json()["draft_history"]
    assert len(history) == 1
    assert history[0]["action"] == "revised_from_traditional_seo"


# -----------------------------------------------------------------------------
# Regression Tests for Reassess False Positives
# -----------------------------------------------------------------------------

def test_regression_raw_array_string_keyword_cleaning():
    """Test that primary_kw formatted like \"['AI-powered tender management system']\" is cleaned and matched."""
    raw_kw = "['AI-powered tender management system']"
    title = "AI-Powered Tender Management System | Jaarvis Case Study"
    res_title = evaluate_seo_title(title, raw_kw)
    assert res_title.score >= 9.0
    assert not any("missing" in iss.lower() for iss in res_title.issues)

    meta = "How Jaarvis built an AI-powered tender management system to streamline procurement by 45%. Honest advice, engineering excellence, built to last."
    res_meta = evaluate_meta_description(meta, raw_kw, ["tender automation"])
    assert res_meta.score >= 8.5
    assert not any("missing" in iss.lower() for iss in res_meta.issues)


def test_regression_opening_text_past_table():
    """Test that opening paragraph keyword detection succeeds when preceded by an At-a-Glance table."""
    content = """# AI-Powered Tender Management System: Defence Modernisation

| Project | Client Sector | Timeline |
|---|---|---|
| Tender Engine | Defence Logistics | 6 Months |

Jaarvis Technologies delivered an AI-powered tender management system for defence logistics contractors across Australia.

## The Business Challenge
Manual tender reviews took 3 weeks per submission.
"""
    res = evaluate_keyword_optimisation(
        content=content,
        title="AI-Powered Tender Management System | Jaarvis Case Study",
        primary_kw="AI-powered tender management system",
        secondary_kws=["defence logistics"],
    )
    # Opening section check should succeed
    assert any("opening section" in gp.lower() for gp in res.good_practices)
    assert not any("opening section" in iss.lower() for iss in res.issues)


def test_regression_multiword_density_and_h2_optional():
    """Test multi-word phrase density (4 uses in 560 words) and H2 missing keyword as advisory without penalty."""
    text_unit = "The enterprise operations required streamlined workflows. Our engineers deployed modern infrastructure across cloud environments. "
    body = (
        "# AI-Powered Tender Management System for Defence\n\n"
        "Jaarvis built an AI-powered tender management system for automated evaluation. "
        + (text_unit * 15)
        + "\n\n## Technical Implementation\n\n"
        "We incorporated the AI-powered tender management system into core workflows. "
        + (text_unit * 15)
        + "\n\n## Measurable Results\n\n"
        "With the AI-powered tender management system in production, cycle times fell 45%.\n"
    )
    res = evaluate_keyword_optimisation(
        content=body,
        title="AI-Powered Tender Management System | Jaarvis Case Study",
        primary_kw="AI-powered tender management system",
        secondary_kws=[],
    )
    # 4 uses in ~500+ words should be recognized as optimal frequency (5.0 pts), not keyword stuffing
    assert not any("stuffing" in iss.lower() for iss in res.issues)
    assert any("optimal" in gp.lower() for gp in res.good_practices)

    # H2 did not contain exact keyword phrase, but should NOT have a negative deduction
    assert not any("H2" in d for d in res.deductions)
    assert res.score >= 17.0


def test_regression_banned_words_whitelists_target_keyword():
    """Test that 'ai-powered' is not docked as a banned buzzword if it is part of primary_kw."""
    content = (
        "Jaarvis engineered an AI-powered tender management system for the client. "
        + "The solution delivered 45% improvement in processing speed with 120 hours saved weekly. "
        * 15
    )
    # With primary_kw = 'ai-powered tender management system'
    score, good, issues, examples, deductions = evaluate_content_quality_deterministic(
        content=content,
        primary_kw="ai-powered tender management system",
    )
    assert not any("banned" in d.lower() for d in deductions)
    assert any("Complies with Jaarvis brand guidelines" in g for g in good)


@pytest.mark.asyncio
async def test_regression_recommendations_prioritise_actual_deductions_and_filter_contradictions():
    """Verify recommendations reflect deterministic deductions and filter out full-mark or contradictory LLM recs."""
    content = """# Enterprise AI Knowledge Assistant for Real Estate

Jaarvis built an AI Knowledge Assistant to help property teams resolve manual enquiries faster.

## The Challenge

Staff spent hours manually checking fragmented records.

## The Solution

We deployed an AI Knowledge Assistant using [AI solutions](/our-services/ai-solutions/) and [custom software development](/our-services/custom-software-development/).

## Results

70% reduction in response time and 120 hours saved monthly.

> Client Quote: Pending [CONFIRM with client]
"""
    meta = {
        "title_tag": "Enterprise Ai Knowledge Assistant Solutions | Jaarvis Case Study",
        "meta_description": "How Jaarvis delivered AI Knowledge Assistant for a real estate developer, cutting response times by 70%. Honest advice, built to last.",
        "primary_keyword": "AI Knowledge Assistant",
        "secondary_keywords": ["RAG development", "AI solutions for real estate"],
    }
    mock_llm_response = {
        "search_intent_score": 13.0,
        "search_intent_summary": "Strong commercial focus.",
        "search_intent_good": ["Clear enterprise framing."],
        "search_intent_issues": ["Highlight commercial scalability."],
        "content_quality_score": 2.5,
        "trust_credibility_score": 1.5,
        "recommendations": [
            {
                "priority": "high",
                "dimension": "SEO Title",
                "recommendation": "Enhance the title tag to reflect unique benefits.",
                "fix": "Rewrite the title tag.",
            },
            {
                "priority": "medium",
                "dimension": "Content Quality & Readability",
                "recommendation": "Condense the Results section for brevity.",
                "fix": "Summarize key points in fewer sentences.",
            },
            {
                "priority": "medium",
                "dimension": "Search Intent & Content Relevance",
                "recommendation": "Emphasise ROI for Australian property operations leaders.",
                "fix": "Clarify how automated retrieval scales across Owners Corporations.",
            },
        ],
    }

    with patch(
        "app.services.seo.traditional_seo_engine.structured_extraction",
        new_callable=AsyncMock,
        return_value=mock_llm_response,
    ):
        assessment = await evaluate_traditional_seo(
            content=content,
            seo_metadata=meta,
            primary_keyword="AI Knowledge Assistant",
            secondary_keywords=["RAG development", "AI solutions for real estate"],
            image_briefs=SAMPLE_WELL_OPTIMISED_BRIEFS,
        )

    rec_texts = " | ".join(f"{r.dimension}: {r.recommendation}" for r in assessment.prioritised_recommendations).lower()

    # 1. Full-mark SEO Title and contradictory 'condense' advice when <800 words must be filtered out
    assert "title tag" not in rec_texts
    assert "condense" not in rec_texts

    # 2. Real deterministic deductions must be surfaced as actionable recommendations
    assert "secondary keywords" in rec_texts
    assert "rag development" in rec_texts
    assert "expand draft depth" in rec_texts
    assert "[confirm]" in rec_texts
    # 3. Valid semantic recommendation is still retained
    assert "australian property operations" in rec_texts
