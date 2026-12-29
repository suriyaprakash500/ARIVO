"""Shared LangGraph workflow state schema."""

from __future__ import annotations

import operator
from typing import Annotated, Any, TypedDict

from langchain_core.messages import AnyMessage
from langgraph.graph.message import add_messages


class ArivoState(TypedDict, total=False):
    messages: Annotated[list[AnyMessage], add_messages]
    change_control_id: str
    qms_data: dict[str, Any]
    has_adverse_event: bool
    regulatory_assessment: dict[str, Any]
    dossier_sections: dict[str, Any]
    e2b_xml: str
    critic_feedback: list[str]
    critic_pass: bool
    reflection_count: int
    retry_target: str
    llm_error: str | None
    current_agent: str
    next_agent: str
    status: str
    audit_trail: Annotated[list[dict[str, Any]], operator.add]
