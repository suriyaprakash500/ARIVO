"""Pydantic models for M4Q(R2) dossier outputs."""

from __future__ import annotations

from pydantic import BaseModel, Field


class DMCSSection(BaseModel):
    """A section organized by the DMCS pillars."""
    description: str = Field(default="", description="Material identification, nomenclature, and structural/physicochemical characteristics.")
    manufacture: str = Field(default="", description="Manufacturing process, process controls, and critical process parameters.")
    control: str = Field(default="", description="Specifications, analytical methods, validation status, and batch control strategy.")
    storage: str = Field(default="", description="Container closure considerations, stability studies, shelf life, and storage conditions.")


class DossierDraft(BaseModel):
    """Structured LLM output for M4Q(R2) dossier drafting."""
    section_2_3_2: str = Field(description="Module 2.3.2 Overall Control Strategy summarizing the high-level control approach without duplicating Module 3 raw evidence.")
    section_2_3_4: str = Field(description="Module 2.3.4 Development and Manufacture Justification explaining the scientific rationale for the change.")
    core_quality_information: str = Field(description="Module 2.3 Core Quality Information affected by the change.")
    drug_substance: DMCSSection = Field(description="Module 3 Drug Substance DMCS sections (3.2.S.1, 3.2.S.2, 3.2.S.4, 3.2.S.7).")
    drug_product: DMCSSection = Field(description="Module 3 Drug Product DMCS sections (3.2.P.1, 3.2.P.3, 3.2.P.5, 3.2.P.7/3.2.P.8).")
    validation_data: str = Field(description="Validation studies conducted or required; reference unread attachments with [Pending document: <filename>].")
    batch_analyses: str = Field(description="Batch analysis data and disposition; do not fabricate unread results.")
    technical_reports: str = Field(description="Supporting technical reports and QMS attachments referenced for the change.")


class Module23Content(BaseModel):
    """Module 2.3 — Quality Overall Summary."""
    section_2_3_2: str = ""
    section_2_3_4: str = ""
    core_quality_information: str = ""


class Module3Content(BaseModel):
    """Module 3 — Body of Data."""
    drug_substance: DMCSSection = DMCSSection()
    drug_product: DMCSSection = DMCSSection()
    excipients: list[DMCSSection] = []
    validation_data: str = ""
    batch_analyses: str = ""
    technical_reports: str = ""


class DossierOutput(BaseModel):
    change_control_id: str
    module_2_3: Module23Content = Module23Content()
    module_3: Module3Content = Module3Content()
    affected_sections_summary: str = ""
    dmcs_compliance_notes: list[str] = []
