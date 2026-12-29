"""Dossier Structuring Agent (M4Q(R2) Step 2 draft)."""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage

from arivo.agents.llm import get_llm
from arivo.agents.state import ArivoState
from arivo.models.dossier import DossierDraft, DossierOutput, Module23Content, Module3Content
from arivo.tools.dossier_templates import (
    get_module_2_3_template,
    get_module_3_dp_template,
    get_module_3_ds_template,
    get_module_3_validation_template,
)

logger = logging.getLogger(__name__)

_SYSTEM_PROMPT = """You are a senior CMC regulatory writer drafting sections for an eCTD submission aligned to the ICH M4Q(R2) Step 2 draft structure.

Organize content using the DMCS ontology:
- Description: Material identification, nomenclature, structural characteristics
- Manufacture: Manufacturing process, process controls, critical process parameters
- Control: Specifications, analytical methods, validation, batch analysis data
- Storage: Container closure considerations, stability studies, shelf life, storage conditions

Rules:
1. Module 2.3 summarizes the overall control strategy and development justification without duplicating Module 3 detailed evidence.
2. Module 3 contains supporting technical detail, validation summaries, and batch data.
3. Do NOT fabricate unread study results, numerical data, or test outcomes. When citing an attachment filename whose contents were not provided, explicitly write `[Pending document: <filename>]`.
4. Use formal regulatory language and cite relevant ICH guidelines (Q1A, Q2(R2), Q3, Q6A, Q7, Q8-Q14) only where applicable.
5. Populate every field with concise, focused regulatory prose (1-3 paragraphs per section)."""


def _format_site(site: dict[str, Any] | None) -> str:
    if not site:
        return "None"
    return f"{site.get('name', '')}, {site.get('address', '')}, {site.get('country', '')} (role: {site.get('role', 'Unspecified')})"


def dossier_structuring_node(state: ArivoState) -> dict[str, Any]:
    now = datetime.now(timezone.utc).isoformat()
    qms_data = state.get("qms_data", {})
    assessment = state.get("regulatory_assessment", {})
    cc_id = qms_data.get("change_control_id", state.get("change_control_id", ""))

    if not qms_data or not assessment:
        return {
            "dossier_sections": {},
            "status": "error",
            "llm_error": "Insufficient data for dossier drafting",
            "current_agent": "dossier_structuring",
            "messages": [AIMessage(content="[Dossier Structuring] Insufficient data for drafting.")],
            "audit_trail": [{"timestamp": now, "agent": "dossier_structuring", "action": "ERROR", "detail": "Missing QMS or assessment data"}],
        }

    products = qms_data.get("affected_products", [])
    product_name = products[0]["product_name"] if products else "Unknown Product"
    dosage_form = products[0].get("dosage_form", "") if products else ""
    supac = assessment.get("supac", {})
    attachments = qms_data.get("attachments") or []
    capa_refs = qms_data.get("capa_references") or []
    deviation = qms_data.get("deviation")
    ae = qms_data.get("adverse_event")
    critic_feedback = state.get("critic_feedback") or []

    feedback_block = ""
    if critic_feedback:
        feedback_block = "\nPRIOR CRITIC FEEDBACK TO ADDRESS:\n" + "\n".join(f"- {item}" for item in critic_feedback)

    prompt = f"""Draft structured M4Q(R2) dossier content for the following post-approval change:

CHANGE CONTROL: {cc_id}
TITLE: {qms_data.get('title', '')}
PRODUCT: {product_name} ({dosage_form})
CHANGE TYPE: {qms_data.get('change_type', '')}
CURRENT SITE: {_format_site(qms_data.get('current_site'))}
PROPOSED SITE: {_format_site(qms_data.get('proposed_site'))}
CURRENT STATE: {qms_data.get('current_state', '')}
PROPOSED STATE: {qms_data.get('proposed_state', '')}
JUSTIFICATION: {qms_data.get('justification', '')}
GUIDANCE: {supac.get('guidance', '')}
FILING TYPE: {supac.get('filing_type', 'PAS')} (Level {supac.get('level', 'N/A')})
REQUIRED TESTS: {', '.join(supac.get('required_tests', []))}
GAP ANALYSIS: {assessment.get('gap_analysis', '')}
DEVIATION (including analytical results): {deviation if deviation else 'None'}
ADVERSE EVENT: {ae if ae else 'None'}
CAPA REFERENCES: {', '.join(capa_refs) if capa_refs else 'None'}
ATTACHMENT FILENAMES (contents NOT provided — cite as [Pending document: <filename>]): {', '.join(attachments) if attachments else 'None'}{feedback_block}"""

    try:
        llm = get_llm(temperature=0.2).with_structured_output(DossierDraft, method="json_schema")
        draft = llm.invoke([
            SystemMessage(content=_SYSTEM_PROMPT),
            HumanMessage(content=prompt),
        ])
        if not isinstance(draft, DossierDraft):
            draft = DossierDraft.model_validate(draft)
    except Exception:
        logger.exception("Dossier drafting failed", extra={"change_control_id": cc_id})
        return {
            "dossier_sections": {},
            "status": "error",
            "llm_error": "Dossier drafting failed",
            "current_agent": "dossier_structuring",
            "messages": [AIMessage(content=f"[Dossier Structuring] Failed to draft dossier for {cc_id}.")],
            "audit_trail": [
                {
                    "timestamp": now,
                    "agent": "dossier_structuring",
                    "action": "LLM_ERROR",
                    "detail": "Dossier drafting failed",
                }
            ],
        }

    dmcs_notes: list[str] = []
    for material_name, section in (("drug_substance", draft.drug_substance), ("drug_product", draft.drug_product)):
        for pillar in ("description", "manufacture", "control", "storage"):
            if not getattr(section, pillar).strip():
                dmcs_notes.append(f"WARNING: {material_name}.{pillar} is empty — DMCS compliance gap")

    dossier_model = DossierOutput(
        change_control_id=cc_id,
        module_2_3=Module23Content(
            section_2_3_2=draft.section_2_3_2,
            section_2_3_4=draft.section_2_3_4,
            core_quality_information=draft.core_quality_information,
        ),
        module_3=Module3Content(
            drug_substance=draft.drug_substance,
            drug_product=draft.drug_product,
            validation_data=draft.validation_data,
            batch_analyses=draft.batch_analyses,
            technical_reports=draft.technical_reports,
        ),
        affected_sections_summary=f"Affected CTD sections: {', '.join(assessment.get('affected_ctd_sections', []))}",
        dmcs_compliance_notes=dmcs_notes,
    )
    dossier = dossier_model.model_dump()

    m23_rendered = get_module_2_3_template().format(
        control_strategy=dossier["module_2_3"]["section_2_3_2"],
        development_justification=dossier["module_2_3"]["section_2_3_4"],
        core_quality_info=dossier["module_2_3"]["core_quality_information"],
    )
    m3_ds_rendered = get_module_3_ds_template().format(
        name=product_name,
        **dossier["module_3"]["drug_substance"],
    )
    m3_dp_rendered = get_module_3_dp_template().format(
        name=product_name,
        **dossier["module_3"]["drug_product"],
    )
    m3_val_rendered = get_module_3_validation_template().format(
        validation_data=dossier["module_3"]["validation_data"],
        batch_analyses=dossier["module_3"]["batch_analyses"],
        technical_reports=dossier["module_3"]["technical_reports"],
    )

    summary = (
        f"[Dossier Structuring] Drafted M4Q(R2) (Step 2 draft) sections for {cc_id}.\n"
        f"Module 2.3: Sections 2.3.2 (Control Strategy) and 2.3.4 (Development Justification)\n"
        f"Module 3: Drug Substance DMCS, Drug Product DMCS, Validation Data, Batch Analyses\n"
        f"DMCS Compliance Notes: {len(dmcs_notes)} items\n\n"
        f"{m23_rendered}\n\n---\n\n{m3_ds_rendered}\n\n{m3_dp_rendered}\n\n{m3_val_rendered}"
    )

    return {
        "dossier_sections": dossier,
        "current_agent": "dossier_structuring",
        "messages": [AIMessage(content=summary)],
        "audit_trail": [
            {
                "timestamp": now,
                "agent": "dossier_structuring",
                "action": "DOSSIER_DRAFTED",
                "detail": f"M4Q(R2) content drafted for {cc_id}. DMCS notes: {len(dmcs_notes)}.",
                "citations": [
                    "ICH M4Q(R2) Step 2 draft structure",
                    "DMCS Ontology: Description, Manufacture, Control, Storage",
                    f"Regulatory Assessment: {assessment.get('recommended_submission', 'N/A')}",
                ],
            }
        ],
    }
