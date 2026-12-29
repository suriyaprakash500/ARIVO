"""FastAPI API routes for ARIVO."""

from __future__ import annotations

import asyncio
import logging
import uuid
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from arivo.agents.graph import compiled_graph
from arivo.api.websocket import broadcast_event
from arivo.tools.veeva_client import list_change_controls, query_change_control

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api")

_pipeline_runs: dict[str, dict[str, Any]] = {}
_tasks: set[asyncio.Task[Any]] = set()


class TriggerRequest(BaseModel):
    change_control_id: str


class TriggerResponse(BaseModel):
    run_id: str
    status: str
    message: str


class ApproveRequest(BaseModel):
    signer_name: str = "Regulatory Lead (Simulated)"
    meaning: str = "Simulated review sign-off"


@router.get("/change-controls")
async def get_change_controls() -> list[dict[str, Any]]:
    return list_change_controls()


@router.post("/trigger", response_model=TriggerResponse, status_code=202)
async def trigger_pipeline(req: TriggerRequest) -> TriggerResponse:
    lookup = query_change_control(req.change_control_id)
    if lookup.get("responseStatus") != "SUCCESS":
        raise HTTPException(
            status_code=404,
            detail=f"Change control {req.change_control_id} not found",
        )

    run_id = str(uuid.uuid4())
    thread_id = f"arivo-{run_id}"

    _pipeline_runs[run_id] = {
        "run_id": run_id,
        "change_control_id": req.change_control_id,
        "thread_id": thread_id,
        "status": "running",
        "started_at": datetime.now(timezone.utc).isoformat(),
        "completed_at": None,
        "state": None,
        "events": [],
    }

    task = asyncio.create_task(_execute_pipeline(run_id, thread_id, req.change_control_id))
    _tasks.add(task)
    task.add_done_callback(_tasks.discard)

    return TriggerResponse(
        run_id=run_id,
        status="running",
        message=f"Pipeline started for {req.change_control_id}",
    )


async def _execute_pipeline(run_id: str, thread_id: str, cc_id: str) -> None:
    config = {"configurable": {"thread_id": thread_id}}
    initial_state = {"change_control_id": cc_id}
    run = _pipeline_runs[run_id]
    partial_audit: list[dict[str, Any]] = []

    try:
        async for event in compiled_graph.astream(initial_state, config, stream_mode="updates"):
            run["events"].append(_serialize_event(event))
            for node_name, update in event.items():
                audit_entries = update.get("audit_trail") or []
                partial_audit.extend(audit_entries)
                current_agent = update.get("current_agent", node_name)
                await broadcast_event(run_id, {
                    "agent": current_agent,
                    "status": update.get("status", "running"),
                    "message": _extract_message(update),
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                })

        final_state = compiled_graph.get_state(config)
        final_values = final_state.values if final_state else {}
        run["status"] = final_values.get("status", "review")
        run["completed_at"] = datetime.now(timezone.utc).isoformat()
        run["state"] = _serialize_state(final_values)
    except Exception:
        logger.exception("Pipeline execution failed", extra={"run_id": run_id, "change_control_id": cc_id})
        run["status"] = "error"
        run["completed_at"] = datetime.now(timezone.utc).isoformat()
        existing_state = run.get("state") or {}
        existing_state["error"] = "Pipeline execution failed"
        existing_state["status"] = "error"
        existing_state.setdefault("audit_trail", partial_audit)
        run["state"] = existing_state
    finally:
        await broadcast_event(run_id, {
            "agent": "system",
            "status": run["status"],
            "done": True,
            "timestamp": datetime.now(timezone.utc).isoformat(),
        })


@router.get("/pipeline/{run_id}")
async def get_pipeline_state(run_id: str) -> dict[str, Any]:
    run = _pipeline_runs.get(run_id)
    if not run:
        raise HTTPException(status_code=404, detail=f"Run {run_id} not found")
    return run


@router.get("/pipeline/{run_id}/dossier")
async def get_dossier(run_id: str) -> dict[str, Any]:
    run = _pipeline_runs.get(run_id)
    if not run:
        raise HTTPException(status_code=404, detail=f"Run {run_id} not found")
    state = run.get("state") or {}
    return state.get("dossier_sections", {})


@router.get("/pipeline/{run_id}/e2b")
async def get_e2b_xml(run_id: str) -> dict[str, Any]:
    run = _pipeline_runs.get(run_id)
    if not run:
        raise HTTPException(status_code=404, detail=f"Run {run_id} not found")
    state = run.get("state") or {}
    xml = state.get("e2b_xml", "")
    return {"xml": xml, "has_xml": bool(xml)}


@router.get("/audit/{run_id}")
async def get_audit_trail(run_id: str) -> list[dict[str, Any]]:
    run = _pipeline_runs.get(run_id)
    if not run:
        raise HTTPException(status_code=404, detail=f"Run {run_id} not found")
    state = run.get("state") or {}
    return state.get("audit_trail", [])


@router.post("/review/{run_id}/approve")
async def approve_pipeline(run_id: str, body: ApproveRequest | None = None) -> dict[str, str]:
    run = _pipeline_runs.get(run_id)
    if not run:
        raise HTTPException(status_code=404, detail=f"Run {run_id} not found")
    if run["status"] != "review":
        raise HTTPException(
            status_code=400,
            detail=f"Run {run_id} is not in review status (current: {run['status']})",
        )

    signer_name = (
        body.signer_name.strip()
        if body and body.signer_name.strip()
        else "Regulatory Lead (Simulated)"
    )
    meaning = (
        body.meaning.strip()
        if body and body.meaning.strip()
        else "Simulated review sign-off"
    )

    now = datetime.now(timezone.utc).isoformat()
    run["status"] = "approved"
    run["approved_at"] = now

    state = run.get("state") or {}
    audit = state.get("audit_trail", [])
    audit.append({
        "timestamp": now,
        "agent": "human_reviewer",
        "action": "ELECTRONIC_SIGNATURE",
        "detail": "Simulated e-signature applied (demo only — not 21 CFR Part 11 compliant).",
        "signer": signer_name,
        "meaning": meaning,
    })
    state["audit_trail"] = audit
    state["status"] = "approved"
    run["state"] = state

    config = {"configurable": {"thread_id": run["thread_id"]}}
    checkpoint = compiled_graph.get_state(config)
    if checkpoint and checkpoint.values:
        compiled_graph.update_state(config, {"status": "approved"})

    return {
        "status": "approved",
        "message": "Simulated e-signature applied (demo only — not 21 CFR Part 11 compliant).",
        "approved_at": now,
    }


@router.get("/runs")
async def list_runs() -> list[dict[str, Any]]:
    return [
        {
            "run_id": r["run_id"],
            "change_control_id": r["change_control_id"],
            "status": r["status"],
            "started_at": r["started_at"],
            "completed_at": r.get("completed_at"),
        }
        for r in _pipeline_runs.values()
    ]


def _extract_message(update: dict[str, Any]) -> str:
    messages = update.get("messages", [])
    if messages:
        msg = messages[-1]
        return msg.content if hasattr(msg, "content") else str(msg)
    return ""


def _serialize_state(state: dict[str, Any]) -> dict[str, Any]:
    result = {}
    for key, value in state.items():
        if key == "messages":
            result[key] = [
                {"role": getattr(m, "type", "unknown"), "content": getattr(m, "content", str(m))}
                for m in value
            ]
        else:
            result[key] = value
    return result


def _serialize_event(event: dict[str, Any]) -> dict[str, Any]:
    result = {}
    for node_name, update in event.items():
        serialized = {}
        for k, v in update.items():
            if k == "messages":
                serialized[k] = [
                    {"role": getattr(m, "type", "unknown"), "content": getattr(m, "content", str(m))}
                    for m in v
                ]
            else:
                serialized[k] = v
        result[node_name] = serialized
    return result
