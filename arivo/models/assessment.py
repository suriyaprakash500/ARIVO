"""Pydantic models for regulatory assessment outputs."""

from __future__ import annotations

from pydantic import BaseModel, Field


class SUPACClassification(BaseModel):
    guidance: str
    change_category: str
    level: int
    filing_type: str
    required_tests: list[str]
    documentation_required: list[str]
    level_description: str = ""
    multi_change_rule: str = ""


class EMAVariation(BaseModel):
    variation_type: str
    description: str
    examples: list[str] = []


class AssessmentNarrative(BaseModel):
    gap_analysis: str = Field(
        description="Concise regulatory gap analysis explaining the applicable guidance, classification level, required testing/documentation, special considerations, and EU variation impact when applicable."
    )
    strategy_summary: str = Field(
        description="Recommended regulatory filing strategy and submission approach."
    )


class RegulatoryAssessment(BaseModel):
    change_control_id: str
    supac: SUPACClassification
    ema: EMAVariation | None = None
    overall_risk: str
    recommended_submission: str
    affected_ctd_sections: list[str]
    gap_analysis: str
    strategy_summary: str
    citations: list[str]
