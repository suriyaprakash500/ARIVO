"""Regulatory Assessment Agent."""

from __future__ import annotations

import logging
import re
from datetime import datetime, timezone
from typing import Any

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage

from arivo.agents.llm import get_llm
from arivo.agents.state import ArivoState
from arivo.models.assessment import AssessmentNarrative
from arivo.tools.regulatory_rules import apply_multi_change_rule, classify_ema, classify_supac

logger = logging.getLogger(__name__)

_SYSTEM_PROMPT = """You are a senior regulatory affairs specialist working in CMC (Chemistry, Manufacturing, and Controls) for pharmaceutical post-approval changes.

Evaluate the manufacturing change classified by the deterministic rules engine and produce a concise gap analysis and strategy summary.

Requirements:
1. Reference the exact guidance selected by the rules engine (SUPAC-IR, SUPAC-SS, or 21 CFR 314.70).
2. Explain why the change falls into the assigned level.
3. Identify required testing and documentation without inventing requirements absent from the guidance.
4. Address relevant quality defects, CAPAs, adverse events, or site differences when present.
5. Note EU variation classification only when EU is listed in affected markets; otherwise state EU variation is not applicable.
6. Keep prose formal, concise, and suitable for a regulatory strategy document."""

_RISK_MAP = {"Annual Report": "Low", "CBE-0": "Low", "CBE-30": "Medium", "PAS": "High"}
_EMA_NOT_APPLICABLE = {
    "variation_type": "Not applicable",
    "description": "No EU markets listed for affected product(s).",
    "examples": [],
}


def _material_role(qms_data: dict[str, Any]) -> str:
    roles = []
    for key in ("current_site", "proposed_site"):
        site = qms_data.get(key) or {}
        role = site.get("role", "")
        if role and role not in roles:
            roles.append(role)
    return ", ".join(roles)


def _affected_ctd_sections(change_type: str, material_role: str) -> list[str]:
    sections = ["2.3.2", "2.3.4"]
    ct_lower = change_type.lower()
    role_lower = material_role.lower()
    is_ds = "drug substance" in role_lower or bool(re.search(r"\bapi\b", role_lower))
    is_dp = "drug product" in role_lower

    if "site" in ct_lower or "manufacturing" in ct_lower:
        if is_ds:
            sections.extend(["3.2.S.2", "3.2.S.4", "3.2.S.7"])
        if is_dp or not is_ds:
            sections.extend(["3.2.P.3", "3.2.P.5", "3.2.P.8"])
    if "formulation" in ct_lower or "composition" in ct_lower:
        sections.extend(["3.2.P.1", "3.2.P.3", "3.2.P.5", "3.2.P.8"])
    if "analytical" in ct_lower:
        sections.extend(["3.2.S.4", "3.2.P.5"])
    if "process" in ct_lower:
        sections.extend(["3.2.P.3", "3.2.P.5", "3.2.P.8"])

    return list(dict.fromkeys(sections))


def _format_site(site: dict[str, Any] | None) -> str:
    if not site:
        return "None"
    return f"{site.get('name', '')} ({site.get('country', '')}, role: {site.get('role', 'Unspecified')})"


def regulatory_assessment_node(state: ArivoState) -> dict[str, Any]:
    now = datetime.now(timezone.utc).isoformat()
    qms_data = state.get("qms_data", {})
    cc_id = qms_data.get("change_control_id", state.get("change_control_id", ""))

    if not qms_data:
        return {
            "regulatory_assessment": {},
            "status": "error",
            "llm_error": "No QMS data available for assessment",
            "current_agent": "regulatory_assessment",
            "messages": [AIMessage(content="[Regulatory Assessment] No QMS data available for assessment.")],
            "audit_trail": [{"timestamp": now, "agent": "regulatory_assessment", "action": "ERROR", "detail": "No QMS data"}],
        }

    products = qms_data.get("affected_products", [])
    material_role = _material_role(qms_data)
    classifier_input = "\n".join(filter(None, [
        qms_data.get("description", ""),
        f"Current state: {qms_data.get('current_state', '')}",
        f"Proposed state: {qms_data.get('proposed_state', '')}",
        f"Justification: {qms_data.get('justification', '')}",
    ]))

    change_category = qms_data.get("change_category", "")
    if products:
        classifications = [
            classify_supac(
                change_category=change_category,
                dosage_form=p.get("dosage_form", ""),
                change_description=classifier_input,
                material_role=material_role,
            )
            for p in products
        ]
        supac_result = (
            apply_multi_change_rule(classifications)
            if len(classifications) > 1
            else classifications[0]
        )
    else:
        supac_result = classify_supac(
            change_category=change_category,
            dosage_form="",
            change_description=classifier_input,
            material_role=material_role,
        )

    has_eu = any(
        market.upper() == "EU"
        for p in products
        for market in p.get("markets", [])
    )
    ema_result = classify_ema(supac_result["filing_type"]) if has_eu else dict(_EMA_NOT_APPLICABLE)

    overall_risk = _RISK_MAP.get(supac_result["filing_type"], "High")
    affected_sections = _affected_ctd_sections(qms_data.get("change_type", ""), material_role)

    all_products_summary = "; ".join(
        f"{p.get('product_name', '')} ({p.get('dosage_form', '')}, {p.get('strength', '')}, "
        f"{p.get('application_number') or p.get('nda_number', '')}, markets: {', '.join(p.get('markets', []))})"
        for p in products
    ) or "None"

    deviation = qms_data.get("deviation")
    ae = qms_data.get("adverse_event")
    capa_refs = qms_data.get("capa_references") or []

    prompt = f"""Analyze the following pharmaceutical manufacturing change and generate the gap analysis and strategy summary:

CHANGE CONTROL: {cc_id}
TITLE: {qms_data.get('title', '')}
DESCRIPTION: {qms_data.get('description', '')}
CHANGE TYPE: {qms_data.get('change_type', '')}
AFFECTED PRODUCTS: {all_products_summary}
CURRENT SITE: {_format_site(qms_data.get('current_site'))}
PROPOSED SITE: {_format_site(qms_data.get('proposed_site'))}
CURRENT STATE: {qms_data.get('current_state', '')}
PROPOSED STATE: {qms_data.get('proposed_state', '')}
JUSTIFICATION: {qms_data.get('justification', '')}
DEVIATION: {deviation if deviation else 'None'}
ADVERSE EVENT: {ae if ae else 'None'}
CAPA REFERENCES: {', '.join(capa_refs) if capa_refs else 'None'}

DETERMINISTIC CLASSIFICATION:
- Guidance: {supac_result['guidance']}
- Level: {supac_result['level']}
- Filing Type: {supac_result['filing_type']}
- Required Tests: {', '.join(supac_result['required_tests']) or 'None specified'}
- Required Documentation: {', '.join(supac_result['documentation_required']) or 'None specified'}
- Level Description: {supac_result['level_description']}
- EMA Classification: {ema_result['variation_type']}"""

    try:
        llm = get_llm(temperature=0.1).with_structured_output(AssessmentNarrative, method="json_schema")
        narrative = llm.invoke([
            SystemMessage(content=_SYSTEM_PROMPT),
            HumanMessage(content=prompt),
        ])
        if not isinstance(narrative, AssessmentNarrative):
            narrative = AssessmentNarrative.model_validate(narrative)
        gap_analysis = narrative.gap_analysis.strip()
        strategy_summary = narrative.strategy_summary.strip()
    except Exception:
        logger.exception("Regulatory narrative generation failed", extra={"change_control_id": cc_id})
        return {
            "regulatory_assessment": {},
            "status": "error",
            "llm_error": "Regulatory narrative generation failed",
            "current_agent": "regulatory_assessment",
            "messages": [AIMessage(content=f"[Regulatory Assessment] Failed to generate narrative for {cc_id}.")],
            "audit_trail": [
                {
                    "timestamp": now,
                    "agent": "regulatory_assessment",
                    "action": "LLM_ERROR",
                    "detail": "Regulatory narrative generation failed",
                }
            ],
        }

    assessment = {
        "change_control_id": cc_id,
        "supac": supac_result,
        "ema": ema_result,
        "overall_risk": overall_risk,
        "recommended_submission": supac_result["filing_type"],
        "affected_ctd_sections": affected_sections,
        "gap_analysis": gap_analysis,
        "strategy_summary": strategy_summary,
        "citations": [
            f"Regulatory Guidance: {supac_result['guidance']}",
            f"Classification Rule: Level {supac_result['level']} — {supac_result['level_description']}",
            f"EMA Mapping: {ema_result['variation_type']}",
        ],
    }

    summary = (
        f"[Regulatory Assessment] Completed assessment for {cc_id}.\n"
        f"Classification: {supac_result['guidance']} — Level {supac_result['level']} ({supac_result['filing_type']})\n"
        f"EMA Classification: {ema_result['variation_type']}\n"
        f"Overall Risk: {overall_risk}\n"
        f"Affected CTD Sections: {', '.join(affected_sections)}\n"
        f"Required Tests: {', '.join(supac_result['required_tests'])}\n\n"
        f"Gap Analysis:\n{gap_analysis}\n\n"
        f"Strategy:\n{strategy_summary}"
    )

    return {
        "regulatory_assessment": assessment,
        "current_agent": "regulatory_assessment",
        "messages": [AIMessage(content=summary)],
        "audit_trail": [
            {
                "timestamp": now,
                "agent": "regulatory_assessment",
                "action": "ASSESSMENT_COMPLETE",
                "detail": f"Level {supac_result['level']} → {supac_result['filing_type']}. EMA: {ema_result['variation_type']}. Risk: {overall_risk}.",
                "citations": assessment["citations"],
            }
        ],
    }
