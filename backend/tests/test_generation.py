"""Tests for case study generation service."""

from __future__ import annotations

import pytest
from unittest.mock import AsyncMock, patch

from app.services.interview_state import (
    InterviewStateManager,
    TopicState,
    default_interview_progress,
    default_project_data,
    INTERVIEW_TOPICS,
    OPTIONAL_TOPICS,
)

pytestmark = pytest.mark.asyncio

MOCK_DRAFT = """# Custom Software for Melbourne Logistics Co | Jaarvis Case Study

## At-a-Glance

| Dimension | Detail |
|---|---|
| Client | Melbourne Logistics Co |
| Industry | Logistics |
| Region | Melbourne, Australia |
| Hero Services | Custom Software Development |
| Tech Stack | Python, PostgreSQL, FastAPI |
| Timeline | 12 weeks |

## Executive Summary

Jaarvis Technologies delivered a custom logistics management system for Melbourne Logistics Co, replacing a manual spreadsheet process and reducing order processing time by 40% [CONFIRM].

## The Challenge

Melbourne Logistics Co managed all inbound and outbound orders through spreadsheets shared across five team members.

## The Solution & Delivery

Jaarvis built a web-based order management system using Python and PostgreSQL.

## Results & Verifiable Impact

Order processing time reduced by 40% [CONFIRM]. The team eliminated duplicate entries.

## Next Steps

Have a similar problem to solve? Talk to us about what you want to achieve.
"""


def _make_full_project():
    data = default_project_data()
    mandatory = [t for t in INTERVIEW_TOPICS if t not in OPTIONAL_TOPICS]
    for topic in mandatory:
        InterviewStateManager.set_field(data, topic, f"Test value for {topic}")
    InterviewStateManager.set_field(data, "client_name", "Melbourne Logistics Co")
    InterviewStateManager.set_field(data, "client_industry", "Logistics")
    InterviewStateManager.set_field(data, "tech_stack", "Python, PostgreSQL")
    InterviewStateManager.set_field(data, "results_quantitative", "40% reduction in processing time")
    return data


async def test_generate_returns_content():
    with patch(
        "app.services.generation.chat_completion",
        new_callable=AsyncMock,
        return_value=MOCK_DRAFT,
    ):
        from app.services.generation import generate_case_study

        result = await generate_case_study(
            project_data=_make_full_project(),
            seo_config={"primary_keyword": "logistics software melbourne"},
            conversation_history=[],
        )

    assert "content" in result
    assert len(result["content"]) > 100
    assert "seo_metadata" in result
    assert "image_briefs" in result
    assert "validation" in result
    assert "word_count" in result


async def test_generate_includes_seo_metadata():
    with patch(
        "app.services.generation.chat_completion",
        new_callable=AsyncMock,
        return_value=MOCK_DRAFT,
    ):
        from app.services.generation import generate_case_study

        result = await generate_case_study(
            project_data=_make_full_project(),
            seo_config={"primary_keyword": "custom logistics software"},
            conversation_history=[],
        )

    seo = result["seo_metadata"]
    assert "title_tag" in seo
    assert "meta_description" in seo
    assert "url_slug" in seo


async def test_generate_produces_image_briefs():
    with patch(
        "app.services.generation.chat_completion",
        new_callable=AsyncMock,
        return_value=MOCK_DRAFT,
    ):
        from app.services.generation import generate_case_study

        result = await generate_case_study(
            project_data=_make_full_project(),
            seo_config={},
            conversation_history=[],
        )

    assert isinstance(result["image_briefs"], list)
    assert len(result["image_briefs"]) >= 1
    assert any(b["type"] == "hero_image" for b in result["image_briefs"])


async def test_revise_does_not_restart_interview():
    """Revision should update the draft without touching project_data."""
    original_project = _make_full_project()
    original_solution = original_project["solution_description"]

    with patch(
        "app.services.generation.chat_completion",
        new_callable=AsyncMock,
        return_value=MOCK_DRAFT.replace("40%", "45%"),
    ):
        from app.services.generation import revise_case_study

        result = await revise_case_study(
            current_content=MOCK_DRAFT,
            revision_instructions="Update the efficiency figure to 45%.",
            project_data=original_project,
            seo_config={},
        )

    assert "content" in result
    # Project data must not be modified by revision
    assert original_project["solution_description"] == original_solution


async def test_validation_runs_after_generation():
    draft_with_banned = MOCK_DRAFT + "\nThis is a cutting-edge seamless solution."

    with patch(
        "app.services.generation.chat_completion",
        new_callable=AsyncMock,
        return_value=draft_with_banned,
    ):
        from app.services.generation import generate_case_study

        result = await generate_case_study(
            project_data=_make_full_project(),
            seo_config={"primary_keyword": "logistics software"},
            conversation_history=[],
        )

    warnings = result["validation"]["warnings"]
    # The banned words check should catch 'cutting-edge' and 'seamless'
    banned_warnings = [w for w in warnings if "cutting-edge" in w or "seamless" in w]
    assert len(banned_warnings) >= 1


async def test_generate_removes_confirm_markers_for_user_confirmed_fields():
    """When project fields are user-confirmed, [CONFIRM] markers must be removed from the draft."""
    from app.services.checkpoint import confirm_all_populated_fields
    from app.services.generation import generate_case_study

    project = _make_full_project()
    project["client_feedback"] = "Great work by Jaarvis team."
    confirm_all_populated_fields(project)

    with patch(
        "app.services.generation.chat_completion",
        new_callable=AsyncMock,
        return_value=MOCK_DRAFT,
    ):
        result = await generate_case_study(
            project_data=project,
            seo_config={"primary_keyword": "logistics software"},
            conversation_history=[],
        )

    # All [CONFIRM] tags should have been stripped
    assert "[CONFIRM]" not in result["content"]
    assert len(result["validation"]["unconfirmed_claims"]) == 0


async def test_generation_prompt_includes_secondary_keywords_placement_and_testimonial_rules():
    """Verify #1, #4, #5, #6 prompt rules without modifying other behavior."""
    from app.services.checkpoint import confirm_all_populated_fields
    from app.services.generation import _build_generation_prompt, generate_case_study
    from app.services.seo.seo_service import generate_seo_metadata

    project = _make_full_project()
    project["client_feedback"] = "__declined__"
    confirm_all_populated_fields(project)

    seo_cfg = {
        "primary_keyword": "custom logistics software",
        "secondary_keywords": ["warehouse automation", "dispatch software"],
    }
    seo_meta = generate_seo_metadata(project, seo_cfg)
    assert seo_meta["secondary_keywords"] == ["warehouse automation", "dispatch software"]

    prompt = _build_generation_prompt(project, seo_meta)
    # #1 Secondary keywords passed
    assert "warehouse automation, dispatch software" in prompt
    # #4 Keyword placement & frequency guidance
    assert "3–4 total natural occurrences" in prompt
    assert "very first narrative sentence of the Executive Summary" in prompt
    # #5 Declined testimonial must omit placeholder instead of forcing [CONFIRM with client]
    assert "OMIT the Client Perspective / testimonial section entirely" in prompt
    # #6 At-a-Glance placement aligned at end after Next Steps
    assert "starting directly with the # H1 heading followed immediately by ## Executive Summary" in prompt
    assert "at the end after ## Next Steps" in prompt

    # Pending testimonial explicitly preserves [CONFIRM with client] instruction
    project_pending = _make_full_project()
    project_pending["client_feedback"] = "Quote is pending client sign-off"
    prompt_pending = _build_generation_prompt(project_pending, seo_meta)
    assert "[CONFIRM with client]" in prompt_pending

    # Also ensure stray [CONFIRM with client] is cleaned when confirmed & declined
    draft_with_stray = MOCK_DRAFT + "\n\nClient quote pending review [CONFIRM with client]."
    with patch(
        "app.services.generation.chat_completion",
        new_callable=AsyncMock,
        return_value=draft_with_stray,
    ):
        res = await generate_case_study(project, seo_cfg, [])
    assert "[CONFIRM with client]" not in res["content"]


async def test_generation_prompt_enforces_omitted_consequences_plain_keywords_and_at_a_glance_fidelity():
    """Verify prompt guards against invented consequences, bolded keywords, and guessed At-a-Glance fields."""
    from app.services.generation import _build_generation_prompt
    from app.services.seo.seo_service import generate_seo_metadata

    project = _make_full_project()
    project["operational_consequences"] = None
    seo_meta = generate_seo_metadata(project, {"primary_keyword": "custom logistics software"})
    prompt = _build_generation_prompt(project, seo_meta)

    assert "OMIT any speculative commercial or growth consequences" in prompt
    assert "NEVER bold keywords (**...**) just to highlight them" in prompt
    assert "ONLY include Engagement Model or Timeline rows if explicitly stated" in prompt


async def test_skill_bundle_prompt_modes_reduce_bloat():
    """Scoped prompt modes omit irrelevant workflow/reference sections."""
    from app.skills.loader import load_skill

    bundle = load_skill()
    full_prompt = bundle.build_system_prompt(mode="full")
    draft_prompt = bundle.build_system_prompt(mode="draft")
    interview_prompt = bundle.build_system_prompt(mode="interview")

    assert len(draft_prompt) < len(full_prompt)
    assert len(interview_prompt) < len(full_prompt)
    assert "### Phase 2" in full_prompt
    assert "### Phase 2" not in draft_prompt
    assert "VISUAL ASSET" not in draft_prompt
    assert "### Phase 2" not in interview_prompt
    assert "### Phase 3" not in interview_prompt
    assert "Phase 2:" not in interview_prompt
    assert "Three-Tier Evidence Classification" not in interview_prompt
    assert "CASE STUDY TEMPLATE" not in interview_prompt
    assert "3.8X ROI" not in draft_prompt
    assert "42% operational efficiency" not in draft_prompt


async def test_post_generation_grounding_pass_fixes_and_guards_truncation():
    """Two-step fact-check critic + Markdown repair applies valid fixes and guards truncation."""
    from app.services.generation import generate_case_study

    project = _make_full_project()
    seo_cfg = {"primary_keyword": "custom logistics software"}
    fixed_draft = MOCK_DRAFT.replace("Melbourne Logistics Co", "Melbourne Freight Co")

    with (
        patch(
            "app.services.generation.chat_completion",
            new_callable=AsyncMock,
            side_effect=[MOCK_DRAFT, fixed_draft],
        ) as mock_chat,
        patch(
            "app.services.llm_client.structured_extraction",
            new_callable=AsyncMock,
            return_value={
                "status": "fail",
                "unsupported_claims": ["Client name mismatch"],
                "omitted_metrics": [],
                "keyword_gaps": [],
                "brand_issues": [],
            },
        ) as mock_critic,
    ):
        res = await generate_case_study(project, seo_cfg, [])

    assert mock_critic.await_count == 2
    assert mock_chat.await_count == 2
    assert "Melbourne Freight Co" in res["content"]

    with (
        patch(
            "app.services.generation.chat_completion",
            new_callable=AsyncMock,
            side_effect=[MOCK_DRAFT, "Too short"],
        ),
        patch(
            "app.services.llm_client.structured_extraction",
            new_callable=AsyncMock,
            return_value={"status": "fail", "unsupported_claims": ["Claim"]},
        ),
    ):
        res_truncated = await generate_case_study(project, seo_cfg, [])

    assert "Melbourne Logistics Co" in res_truncated["content"]


async def test_context_adaptive_prompt_targets_sparse_and_rich_inputs():
    """Sparse input targets 400-600 words with verified domain grounding; rich input targets 800-1,200."""
    from app.services.generation import _build_generation_prompt
    from app.services.seo.seo_service import generate_seo_metadata

    rich_project = _make_full_project()
    InterviewStateManager.set_field(
        rich_project,
        "business_challenge",
        "Manual spreadsheets and fragmented email chains delayed daily dispatch across five warehouses and created inventory errors.",
    )
    InterviewStateManager.set_field(
        rich_project,
        "solution_description",
        "Jaarvis built a centralised logistics order and dispatch management web application integrating ERP and carrier APIs.",
    )
    InterviewStateManager.set_field(
        rich_project,
        "key_functionalities",
        "Automated order intake, carrier rate comparison, live dispatch status tracking, exception alerts, and daily ops reporting.",
    )
    InterviewStateManager.set_field(
        rich_project,
        "existing_processes",
        "Shared Excel workbooks updated manually by dispatch coordinators twice per day across multiple regional depots.",
    )
    InterviewStateManager.set_field(
        rich_project,
        "operational_consequences",
        "High rework rates, missed carrier cutoffs, and limited capacity to scale daily shipment volume.",
    )
    seo_rich = generate_seo_metadata(rich_project, {"primary_keyword": "custom logistics software"})
    rich_prompt = _build_generation_prompt(rich_project, seo_rich)
    assert "RICH" in rich_prompt
    assert "800–1,200" in rich_prompt

    sparse_project = default_project_data()
    InterviewStateManager.set_field(sparse_project, "project_name", "Logistics Portal")
    InterviewStateManager.set_field(sparse_project, "client_name", "Australian Logistics Firm")
    InterviewStateManager.set_field(sparse_project, "business_challenge", "Manual spreadsheets slowed dispatch.")
    InterviewStateManager.set_field(sparse_project, "solution_description", "Built an automated logistics portal.")
    InterviewStateManager.set_field(sparse_project, "results_qualitative", "Faster coordination and reduced manual work.")
    seo_sparse = generate_seo_metadata(sparse_project, {"primary_keyword": "logistics portal"})
    sparse_prompt = _build_generation_prompt(sparse_project, seo_sparse)
    assert "SPARSE" in sparse_prompt
    assert "400–600" in sparse_prompt
    assert "general industry context" in sparse_prompt


async def test_prompt_forbids_invented_quote_attribution_and_rejected_alternatives():
    """Generation prompt forbids invented speaker titles and unstated rejected alternatives."""
    from app.services.generation import _build_generation_prompt
    from app.services.seo.seo_service import generate_seo_metadata

    project = _make_full_project()
    project["alternatives_considered"] = None
    project["client_feedback"] = "the efficiency improved"
    seo_meta = generate_seo_metadata(project, {"primary_keyword": "ai customer support automation"})
    prompt = _build_generation_prompt(project, seo_meta)

    assert "NEVER invent a speaker title or role" in prompt
    assert "OMIT any comparison against rejected alternatives" in prompt


async def test_keyword_grounding_triggers_repair_and_syncs_interview_keywords():
    """Missing primary/secondary keywords in body or subheadings deterministically trigger repair."""
    from app.services.generation import generate_case_study

    project = _make_full_project()
    project["seo_keywords"] = "Custom Logistics Software, Logistics Workflow Automation"
    seo_cfg = {"primary_keyword": "Custom Logistics Software", "secondary_keywords": ["Logistics Workflow Automation"]}
    repaired_md = (
        MOCK_DRAFT.replace(
            "# Custom Software for Melbourne Logistics Co | Jaarvis Case Study",
            "# Custom Logistics Software | Jaarvis Case Study",
        )
        .replace(
            "## The Solution & Delivery",
            "## The Solution & Delivery: Logistics Workflow Automation",
        )
        .replace(
            "Jaarvis built a web-based order management system using Python and PostgreSQL.",
            "Jaarvis built Custom Logistics Software using Python and PostgreSQL to power Logistics Workflow Automation.",
        )
    )

    with (
        patch(
            "app.services.generation.chat_completion",
            new_callable=AsyncMock,
            side_effect=[MOCK_DRAFT, repaired_md],
        ) as mock_chat,
        patch(
            "app.services.llm_client.structured_extraction",
            new_callable=AsyncMock,
            return_value={"status": "pass"},
        ),
    ):
        res = await generate_case_study(project, seo_cfg, [])

    assert mock_chat.await_count == 2
    assert "Logistics Workflow Automation" in res["content"]
