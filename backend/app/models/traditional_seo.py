"""Pydantic models for Custom Traditional SEO Scoring Engine."""

from __future__ import annotations

from typing import Any, Optional
from pydantic import BaseModel, ConfigDict, Field


class DimensionDetail(BaseModel):
    """Evaluation result for one of the 9 SEO dimensions."""
    model_config = ConfigDict(extra="allow")

    key: str                                # e.g. 'seo_title', 'meta_description'
    name: str                               # Human-readable title
    weight: int                             # Max points (e.g. 10, 20, 15, 5)
    score: float                            # Earned points (0 <= score <= weight)
    percentage: float                       # Score as % (0 - 100)
    verdict: str                            # 'Good', 'Needs Improvement', 'Critical Issue'
    summary: str                            # High-level assessment
    good_practices: list[str] = Field(default_factory=list)
    issues: list[str] = Field(default_factory=list)
    examples: list[str] = Field(default_factory=list)   # Quotes / exact observations from draft
    deductions: list[str] = Field(default_factory=list) # Explanation of lost marks


class TraditionalSEORecommendation(BaseModel):
    """Actionable improvement recommendation."""
    model_config = ConfigDict(extra="allow")

    priority: str                           # 'high', 'medium', 'low'
    dimension: str                          # Dimension name
    recommendation: str                     # What to do
    fix: Optional[str] = None               # Specific concrete instruction or text
    example: Optional[str] = None           # Context from the current draft


class TraditionalSEOAssessment(BaseModel):
    """Complete Traditional SEO assessment output."""
    model_config = ConfigDict(extra="allow")

    overall_score: int                      # Total score 0 - 100
    grade: str                              # 'A', 'B', 'C', 'D', 'F'
    dimension_scores: dict[str, DimensionDetail] = Field(default_factory=dict)
    good_practices: list[str] = Field(default_factory=list)
    issues_requiring_attention: list[str] = Field(default_factory=list)
    prioritised_recommendations: list[TraditionalSEORecommendation] = Field(default_factory=list)
    metadata: dict[str, Any] = Field(default_factory=dict)
    assessed_at: str
    primary_keyword: str
    secondary_keywords: list[str] = Field(default_factory=list)
    word_count: int
    source: str = "Jaarvis Custom Traditional SEO Engine"
    disclaimer: str = (
        "Internal deterministic & semantic on-page SEO assessment calculated directly against "
        "Jaarvis brand, editorial, and commercial search standards."
    )


class AssessTraditionalSEORequest(BaseModel):
    """Request payload for running traditional SEO assessment."""
    text: Optional[str] = None
    primary_keyword: Optional[str] = None
    secondary_keywords: Optional[list[str]] = None


class ReviseWithTraditionalSEORequest(BaseModel):
    """Request payload for revising draft with traditional SEO recommendations."""
    selected_recommendations: list[str] = Field(default_factory=list)
    additional_instructions: Optional[str] = None

