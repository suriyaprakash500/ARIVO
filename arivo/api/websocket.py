"""WebSocket endpoint for live pipeline updates."""

from __future__ import annotations

import json
from typing import Any

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

router = APIRouter()

_connections: dict[str, set[WebSocket]] = {}


@router.websocket("/ws/{run_id}")
async def websocket_endpoint(websocket: WebSocket, run_id: str) -> None:
    await websocket.accept()
    _connections.setdefault(run_id, set()).add(websocket)
    try:
        while True:
            await websocket.receive_text()
    except WebSocketDisconnect:
        pass
    finally:
        conns = _connections.get(run_id)
        if conns is not None:
            conns.discard(websocket)
            if not conns:
                _connections.pop(run_id, None)


async def broadcast_event(run_id: str, event: dict[str, Any]) -> None:
    conns = _connections.get(run_id)
    if not conns:
        return
    payload = json.dumps(event)
    dead: list[WebSocket] = []
    for ws in list(conns):
        try:
            await ws.send_text(payload)
        except Exception:
            dead.append(ws)
    if dead:
        current = _connections.get(run_id)
        if current is not None:
            for ws in dead:
                current.discard(ws)
            if not current:
                _connections.pop(run_id, None)
