"""Deterministic Supervisor / Orchestrator Agent."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from langchain_core.messages import AIMessage

from arivo.agents.state import ArivoState

_VALID_RETRY_TARGETS = frozenset({"regulatory_assessment", "dossier_structuring", "pv_e2b"})


def supervisor_node(state: ArivoState) -> dict[str, Any]:
    now = datetime.now(timezone.utc).isoformat()

    has_qms = bool(state.get("qms_data"))
    has_assessment = bool(state.get("regulatory_assessment"))
    has_dossier = bool(state.get("dossier_sections"))
    has_ae = state.get("has_adverse_event", False)
    has_e2b = bool(state.get("e2b_xml"))
    critic_pass = state.get("critic_pass", False)
    current = state.get("current_agent", "")
    upstream_error = state.get("status") == "error" or bool(state.get("llm_error"))

    if upstream_error:
        next_agent = "END"
        reason = "Upstream agent reported an error — halting pipeline"
    elif not has_qms:
        next_agent = "qms_extraction"
        reason = "No QMS data available — initiating extraction"
    elif not has_assessment:
        next_agent = "regulatory_assessment"
        reason = "QMS data extracted — initiating regulatory assessment"
    elif not has_dossier:
        next_agent = "dossier_structuring"
        reason = "Assessment complete — initiating M4Q(R2) dossier drafting"
    elif has_ae and not has_e2b:
        next_agent = "pv_e2b"
        reason = "Adverse event detected — routing to PV E2B(R3) formatting"
    elif current == "critic" and not critic_pass:
        target = state.get("retry_target", "")
        next_agent = target if target in _VALID_RETRY_TARGETS else "dossier_structuring"
        reason = f"Critic found blocking issues — routing back to {next_agent}"
    elif current != "critic":
        next_agent = "critic"
        reason = "All drafting complete — routing to critic for validation"
    else:
        next_agent = "END"
        reason = "Critic passed — pipeline complete, awaiting human review"

    if upstream_error:
        new_status = "error"
    elif next_agent == "END":
        new_status = "review"
    else:
        new_status = "running"

    message = f"[Supervisor] Routing decision: {reason} → {next_agent}"

    return {
        "next_agent": next_agent,
        "current_agent": "supervisor",
        "status": new_status,
        "messages": [AIMessage(content=message)],
        "audit_trail": [
            {
                "timestamp": now,
                "agent": "supervisor",
                "action": "ROUTING_DECISION",
                "detail": f"{reason}. Next: {next_agent}.",
            }
        ],
    }
