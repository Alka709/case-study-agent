"""SEO configuration and keyword API."""

from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm.attributes import flag_modified

from app.core.database import get_db
from app.models.traditional_seo import (
    AssessTraditionalSEORequest,
    ReviseWithTraditionalSEORequest,
    TraditionalSEOAssessment,
)
from app.services.generation import revise_case_study
from app.services.session_service import SessionService
from app.services.seo.seo_service import generate_seo_metadata, suggest_keywords
from app.services.seo.traditional_seo_engine import evaluate_traditional_seo
from app.services.workflow import WorkflowState

router = APIRouter(prefix="/sessions/{session_id}/seo", tags=["seo"])


class UpdateSEORequest(BaseModel):
    primary_keyword: str | None = None
    secondary_keywords: list[str] | None = None
    keyword_source: str | None = None


@router.get("/")
async def get_seo_config(
    session_id: str,
    db: AsyncSession = Depends(get_db),
) -> dict:
    svc = SessionService(db)
    session = await svc.get_session(session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found.")

    seo_config = session.seo_config or {}
    metadata = generate_seo_metadata(session.project_data or {}, seo_config)
    return {
        "seo_config": seo_config,
        "generated_metadata": metadata,
    }


@router.patch("/")
async def update_seo_config(
    session_id: str,
    request: UpdateSEORequest,
    db: AsyncSession = Depends(get_db),
) -> dict:
    svc = SessionService(db)
    session = await svc.get_session(session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found.")

    updates = request.model_dump(exclude_none=True)
    if updates.get("primary_keyword") or updates.get("secondary_keywords"):
        updates["keyword_source"] = updates.get("keyword_source", "user_provided")

    config = await svc.update_seo_config(session, updates)
    return {"seo_config": config}


@router.get("/suggestions")
async def get_keyword_suggestions(
    session_id: str,
    db: AsyncSession = Depends(get_db),
) -> dict:
    svc = SessionService(db)
    session = await svc.get_session(session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found.")

    suggestions = await svc.get_keyword_suggestions(session)
    return {"suggestions": suggestions}


@router.get("/metadata")
async def get_seo_metadata(
    session_id: str,
    db: AsyncSession = Depends(get_db),
) -> dict:
    svc = SessionService(db)
    session = await svc.get_session(session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found.")

    metadata = generate_seo_metadata(session.project_data or {}, session.seo_config or {})
    return {"metadata": metadata}


# -----------------------------------------------------------------------------
# Custom Traditional SEO Scoring Engine Endpoints
# -----------------------------------------------------------------------------

@router.post("/traditional/assess")
async def assess_traditional_seo(
    session_id: str,
    request: AssessTraditionalSEORequest = AssessTraditionalSEORequest(),
    db: AsyncSession = Depends(get_db),
) -> dict:
    """Evaluate unpublished case study draft across 9 traditional SEO dimensions.

    Generates a deterministic score out of 100 with letter grade and observations.
    """
    svc = SessionService(db)
    session = await svc.get_session(session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found.")

    # 1. Draft text
    text = request.text
    if not text:
        if not session.draft or not session.draft.get("content"):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="No case study draft available to assess. Generate a draft first.",
            )
        text = session.draft.get("content", "")

    # 2. Keywords
    seo_config = session.seo_config or {}
    from app.services.seo.seo_service import _clean_str, _clean_keyword_list
    primary_kw = _clean_str(request.primary_keyword or seo_config.get("primary_keyword"))
    if not primary_kw and session.draft and session.draft.get("seo_metadata"):
        primary_kw = _clean_str(session.draft["seo_metadata"].get("primary_keyword"))

    # If keyword is completely missing, attempt LLM suggestion if none provided
    if not primary_kw and session.project_data:
        try:
            suggested = await suggest_keywords(session.project_data, seo_config)
            primary_kw = _clean_str(suggested.get("primary_keyword", ""))
        except Exception:
            primary_kw = ""

    raw_secondary = request.secondary_keywords or seo_config.get("secondary_keywords") or []
    secondary_kws = _clean_keyword_list(raw_secondary)

    # 3. Metadata & Image briefs
    seo_meta = (
        session.draft.get("seo_metadata")
        if session.draft
        else generate_seo_metadata(session.project_data or {}, seo_config)
    )
    briefs = session.draft.get("image_briefs", []) if session.draft else []

    # 4. Run Evaluation
    assessment: TraditionalSEOAssessment = await evaluate_traditional_seo(
        content=text,
        seo_metadata=seo_meta,
        primary_keyword=primary_kw,
        secondary_keywords=secondary_kws,
        image_briefs=briefs,
    )

    assessment_dict = assessment.model_dump()
    session.traditional_seo_assessment = assessment_dict
    flag_modified(session, "traditional_seo_assessment")

    if session.draft:
        draft = dict(session.draft)
        draft["traditional_seo_assessment"] = assessment_dict
        session.draft = draft
        flag_modified(session, "draft")

    await db.commit()

    return {
        "message": "Traditional SEO assessment completed successfully.",
        "assessment": assessment_dict,
    }


@router.get("/traditional/assessment")
async def get_traditional_seo_assessment(
    session_id: str,
    db: AsyncSession = Depends(get_db),
) -> dict:
    """Retrieve the latest traditional SEO assessment and draft history for a session."""
    svc = SessionService(db)
    session = await svc.get_session(session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found.")

    return {
        "assessment": session.traditional_seo_assessment,
        "draft_history": session.draft_history or [],
    }


@router.post("/traditional/revise")
async def revise_draft_with_traditional_seo(
    session_id: str,
    request: ReviseWithTraditionalSEORequest,
    db: AsyncSession = Depends(get_db),
) -> dict:
    """Revise case study draft applying selected traditional SEO recommendations.

    Preserves current draft version in draft_history.
    Adheres strictly to Jaarvis brand guidelines (Australian English, no buzzwords, no keyword stuffing).
    """
    svc = SessionService(db)
    session = await svc.get_session(session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found.")
    if not session.draft or not session.draft.get("content"):
        raise HTTPException(status_code=400, detail="No draft to revise.")

    if not request.selected_recommendations and not request.additional_instructions:
        raise HTTPException(
            status_code=400,
            detail="No recommendations or instructions provided for revision.",
        )

    # 1. Archive current draft and assessment to history
    history = list(session.draft_history or [])
    history.append({
        "version": len(history) + 1,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "draft": session.draft,
        "traditional_seo_assessment": session.traditional_seo_assessment,
        "action": "revised_from_traditional_seo",
        "recommendations_addressed": request.selected_recommendations,
        "user_instructions": request.additional_instructions,
    })
    session.draft_history = history
    flag_modified(session, "draft_history")

    # 2. Build revision instructions
    instruction_lines = [
        "Revise the case study draft by addressing the following traditional SEO improvements:",
    ]
    for idx, rec in enumerate(request.selected_recommendations, 1):
        instruction_lines.append(f"{idx}. {rec}")

    if request.additional_instructions and request.additional_instructions.strip():
        instruction_lines.append(
            f"\nUser instructions: {request.additional_instructions.strip()}"
        )

    # Resolve target primary keyword for explicit prompt instructions
    seo_config = session.seo_config or {}
    primary_kw = (
        seo_config.get("primary_keyword")
        or (session.draft.get("seo_metadata", {}).get("primary_keyword") if session.draft else None)
        or (session.project_data.get("seo_keywords") if session.project_data else None)
    )

    recs_str = " ".join(request.selected_recommendations).lower()
    if "link" in recs_str:
        instruction_lines.append(
            "\nAllowed Jaarvis Internal Links (embed 2–3 of these exact markdown links naturally into the body text):"
            "\n- [custom software development](/our-services/custom-software-development/)"
            "\n- [AI solutions](/our-services/ai-solutions/)"
            "\n- [ERP and CRM systems](/our-services/erp-crm/)"
            "\n- [IT consulting services](/our-services/it-consulting/)"
            "\n- [managed IT services](/our-services/it-managed-services/)"
            "\n- [dedicated software engineering teams](/our-services/dedicated-teams/)"
        )

    if primary_kw:
        instruction_lines.append(
            f"\nKeyword & Heading Alignment:"
            f"\n- Ensure the single top-level # H1 heading incorporates '{primary_kw}' naturally."
            f"\n- Mention '{primary_kw}' within the opening 100 words (Executive Summary)."
            f"\n- Include '{primary_kw}' or its direct terms in at least one ## H2 subheading."
            f"\n- Naturally distribute '{primary_kw}' 2–4 times across the body without keyword stuffing."
        )

    instruction_lines.append(
        "\nStrict Editorial Guardrails:"
        "\n- Australian English spelling (e.g. 'optimise', 'programme', 'organisation')."
        "\n- Maintain Jaarvis formal, calm, composed tone."
        "\n- Do NOT engage in keyword stuffing (keep keyword density below 2.2%)."
        "\n- Strictly avoid banned buzzwords ('cutting-edge', 'seamless', 'revolutionary', 'robust', 'one-stop shop')."
        "\n- Do NOT invent metrics, client names, statistics or quotes."
    )

    combined_instructions = "\n".join(instruction_lines)

    # 3. Apply revision
    revised = await revise_case_study(
        current_content=session.draft.get("content", ""),
        revision_instructions=combined_instructions,
        project_data=session.project_data,
        seo_config=session.seo_config or {},
        existing_metadata=session.draft.get("seo_metadata"),
        existing_briefs=session.draft.get("image_briefs"),
        selected_recommendations=request.selected_recommendations,
    )

    # 4. Save updated draft and mark assessment for re-run
    session.draft = revised
    session.traditional_seo_assessment = None
    session.workflow_state = WorkflowState.DRAFT_READY.value
    flag_modified(session, "draft")
    flag_modified(session, "traditional_seo_assessment")

    await db.commit()

    return {
        "message": "Draft revised based on selected traditional SEO recommendations.",
        "draft": revised,
        "workflow_state": session.workflow_state,
        "draft_history_count": len(session.draft_history),
    }

