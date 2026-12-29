"""PV E2B(R3) Formatting Agent."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from langchain_core.messages import AIMessage

from arivo.agents.state import ArivoState
from arivo.tools.e2b_builder import FDA_RECEIVER_OID, build_e2b_xml
from arivo.tools.e2b_validator import validate_e2b_xml

_MEDDRA_PATH = Path(__file__).resolve().parent.parent / "data" / "meddra_sample.json"
_MEDDRA_BY_PT: dict[str, str] | None = None


def _load_meddra_by_pt() -> dict[str, str]:
    global _MEDDRA_BY_PT
    if _MEDDRA_BY_PT is None:
        with open(_MEDDRA_PATH, encoding="utf-8") as f:
            entries = json.load(f)
        _MEDDRA_BY_PT = {entry["pt"].lower(): entry["code"] for entry in entries}
    return _MEDDRA_BY_PT


def _build_reaction(raw: dict[str, Any], meddra_by_pt: dict[str, str], default_onset: str) -> dict[str, Any]:
    pt = raw.get("meddra_pt", "")
    code = raw.get("meddra_code", "") or meddra_by_pt.get(pt.lower(), "")
    return {
        "meddra_pt": pt,
        "meddra_code": code,
        "onset_date": raw.get("onset_date", default_onset),
        "outcome": raw.get("outcome", "Unknown"),
        "seriousness_criteria": raw.get("seriousness_criteria", []),
    }


def pv_e2b_node(state: ArivoState) -> dict[str, Any]:
    now = datetime.now(timezone.utc).isoformat()
    qms_data = state.get("qms_data", {})
    ae_data = qms_data.get("adverse_event")

    if not ae_data:
        return {
            "e2b_xml": "",
            "status": "error",
            "current_agent": "pv_e2b",
            "messages": [AIMessage(content="[PV E2B(R3)] No adverse event data available — halting.")],
            "audit_trail": [
                {
                    "timestamp": now,
                    "agent": "pv_e2b",
                    "action": "ERROR",
                    "detail": "Missing adverse event data when PV E2B(R3) node was invoked",
                }
            ],
        }

    meddra_by_pt = _load_meddra_by_pt()
    products = qms_data.get("affected_products", [])
    product_name = products[0]["product_name"] if products else "Unknown"
    deviation = qms_data.get("deviation") or {}
    batch_numbers = deviation.get("batch_numbers") or []
    batch_number = batch_numbers[0] if batch_numbers else ""

    primary_onset = ae_data.get("onset_date", "")
    reactions = [_build_reaction(ae_data, meddra_by_pt, primary_onset)]
    for secondary in ae_data.get("secondary_reactions", []):
        reactions.append(_build_reaction(secondary, meddra_by_pt, primary_onset))

    report_data = {
        "safety_report": {
            "case_id": ae_data.get("ae_id", ""),
            "report_type": "1",
            "seriousness": ae_data.get("seriousness", "Non-Serious"),
            "reporter_type": ae_data.get("reporter_type", ""),
            "patient": {
                "age": ae_data.get("patient_age"),
                "sex": ae_data.get("patient_sex", "UNK"),
                "weight_kg": ae_data.get("patient_weight_kg"),
                "medical_history": "",
            },
            "reactions": reactions,
            "drugs": [
                {
                    "name": ae_data.get("suspect_drug", product_name),
                    "dose": ae_data.get("dose", ""),
                    "route": ae_data.get("route", ""),
                    "indication": ae_data.get("indication", ""),
                    "batch_number": batch_number,
                    "characterization": "1",
                }
            ],
            "narrative_summary": ae_data.get("reaction_description", ""),
        }
    }

    xml_string = build_e2b_xml(report_data)
    validation = validate_e2b_xml(xml_string)

    reaction_summary = ", ".join(f"{r['meddra_pt']} ({r['meddra_code']})" for r in reactions)
    summary_parts = [
        f"[PV E2B(R3)] Generated illustrative E2B(R3)-inspired ICSR for adverse event {ae_data.get('ae_id', '')}.",
        f"Case ID: {ae_data.get('ae_id', '')}",
        f"Patient: {ae_data.get('patient_age', 'UNK')} y/o {ae_data.get('patient_sex', 'UNK')}",
        f"Reactions: {reaction_summary}",
        f"Suspect Drug: {ae_data.get('suspect_drug', '')}" + (f" (Batch {batch_number})" if batch_number else ""),
        f"Outcome: {ae_data.get('outcome', '')}",
        f"Seriousness: {ae_data.get('seriousness', '')}",
        f"\nValidation: {'PASSED' if validation['valid'] else 'FAILED'}",
    ]
    if validation["errors"]:
        summary_parts.append(f"Errors: {'; '.join(validation['errors'])}")
    if validation["warnings"]:
        summary_parts.append(f"Warnings: {'; '.join(validation['warnings'])}")
    summary_parts.append(f"\nXML Length: {len(xml_string)} characters")

    return {
        "e2b_xml": xml_string,
        "current_agent": "pv_e2b",
        "messages": [AIMessage(content="\n".join(summary_parts))],
        "audit_trail": [
            {
                "timestamp": now,
                "agent": "pv_e2b",
                "action": "E2B_GENERATED",
                "detail": (
                    f"E2B(R3) XML for {ae_data.get('ae_id', '')} with {len(reactions)} reaction(s). "
                    f"Valid: {validation['valid']}. Errors: {len(validation['errors'])}. "
                    f"Warnings: {len(validation['warnings'])}."
                ),
                "citations": [
                    "ICH E2B(R3) Implementation Guide (illustrative subset)",
                    f"FDA Receiver OID: {FDA_RECEIVER_OID}",
                    *[f"MedDRA Code: {r['meddra_code']} ({r['meddra_pt']})" for r in reactions],
                ],
            }
        ],
    }
