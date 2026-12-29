"""Critic / Reflection Node."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from langchain_core.messages import AIMessage

from arivo.agents.state import ArivoState
from arivo.tools.e2b_validator import validate_e2b_xml

_MAX_RETRIES = 2


def critic_node(state: ArivoState) -> dict[str, Any]:
    now = datetime.now(timezone.utc).isoformat()
    feedback: list[str] = []
    reflection_count = state.get("reflection_count", 0)

    assessment_failed = False
    dossier_failed = False
    e2b_failed = False

    assessment = state.get("regulatory_assessment", {})
    if not assessment:
        feedback.append("CRITICAL: No regulatory assessment generated.")
        assessment_failed = True
    else:
        if not assessment.get("supac"):
            feedback.append("CRITICAL: SUPAC classification missing.")
            assessment_failed = True
        if not (assessment.get("gap_analysis") or "").strip():
            feedback.append("CRITICAL: Gap analysis is empty.")
            assessment_failed = True
        if not (assessment.get("strategy_summary") or "").strip():
            feedback.append("CRITICAL: Strategy summary is empty.")
            assessment_failed = True

    dossier = state.get("dossier_sections", {})
    if not dossier:
        feedback.append("CRITICAL: No dossier sections generated.")
        dossier_failed = True
    else:
        m23 = dossier.get("module_2_3", {})
        if not (m23.get("section_2_3_2") or "").strip():
            feedback.append("CRITICAL: Module 2.3.2 (Control Strategy) is empty.")
            dossier_failed = True
        if not (m23.get("section_2_3_4") or "").strip():
            feedback.append("CRITICAL: Module 2.3.4 (Development Justification) is empty.")
            dossier_failed = True

        m3 = dossier.get("module_3", {})
        for material in ("drug_substance", "drug_product"):
            mat = m3.get(material, {})
            for pillar in ("description", "manufacture", "control", "storage"):
                if not (mat.get(pillar) or "").strip():
                    feedback.append(f"CRITICAL: Module 3 {material}.{pillar} (DMCS) is empty.")
                    dossier_failed = True

        for field_name in ("validation_data", "batch_analyses", "technical_reports"):
            if not (m3.get(field_name) or "").strip():
                feedback.append(f"CRITICAL: Module 3 {field_name} is empty.")
                dossier_failed = True

        for note in dossier.get("dmcs_compliance_notes", []):
            if note not in feedback:
                feedback.append(note)

    e2b_xml = state.get("e2b_xml", "")
    if state.get("has_adverse_event") and e2b_xml:
        validation = validate_e2b_xml(e2b_xml)
        for err in validation.get("errors", []):
            feedback.append(f"E2B ERROR: {err}")
            e2b_failed = True
        for warn in validation.get("warnings", []):
            feedback.append(f"E2B WARNING: {warn}")
    elif state.get("has_adverse_event") and not e2b_xml:
        feedback.append("CRITICAL: Adverse event detected but no E2B XML generated.")
        e2b_failed = True

    blocking_count = sum(1 for f in feedback if f.startswith(("CRITICAL", "E2B ERROR")))
    is_pass = blocking_count == 0

    if is_pass:
        retry_target = ""
        status = "review"
    elif assessment_failed:
        retry_target = "regulatory_assessment"
        status = "running"
    elif e2b_failed:
        retry_target = "pv_e2b"
        status = "running"
    elif dossier_failed:
        retry_target = "dossier_structuring"
        status = "running"
    else:
        retry_target = "dossier_structuring"
        status = "running"

    if not is_pass and reflection_count >= _MAX_RETRIES:
        status = "error"
        retry_target = ""
        feedback.append(
            f"CRITICAL: Maximum reflection retries ({_MAX_RETRIES}) reached — escalating for manual review."
        )

    summary_parts = [
        f"[Critic] Validation {'PASSED' if is_pass else 'FAILED'} (Reflection #{reflection_count + 1})",
        f"Findings: {len(feedback)} items ({blocking_count} blocking)",
    ]
    for item in feedback:
        summary_parts.append(f"  • {item}")

    if is_pass:
        summary_parts.append("\nPipeline outputs validated. Ready for human review and sign-off.")
    elif status == "error":
        summary_parts.append("\nMaximum retries reached. Escalated for manual review.")
    else:
        summary_parts.append(f"\nRouting back to {retry_target} for correction.")

    return {
        "critic_feedback": feedback,
        "critic_pass": is_pass,
        "retry_target": retry_target,
        "reflection_count": reflection_count + 1,
        "status": status,
        "current_agent": "critic",
        "messages": [AIMessage(content="\n".join(summary_parts))],
        "audit_trail": [
            {
                "timestamp": now,
                "agent": "critic",
                "action": "VALIDATION_COMPLETE",
                "detail": (
                    f"Pass: {is_pass}. Items: {len(feedback)}. Blocking: {blocking_count}. "
                    f"Reflection: {reflection_count + 1}. Retry target: {retry_target or 'none'}."
                ),
            }
        ],
    }
