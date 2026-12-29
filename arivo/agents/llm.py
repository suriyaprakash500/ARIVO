"""Shared Groq LLM factory."""

from __future__ import annotations

from langchain_groq import ChatGroq

from arivo.config import settings


def get_llm(temperature: float = 0.1) -> ChatGroq:
    if not settings.groq_api_key.strip():
        raise ValueError("GROQ_API_KEY is not configured")
    return ChatGroq(
        model=settings.groq_model,
        api_key=settings.groq_api_key,
        temperature=temperature,
        timeout=30,
        max_retries=2,
    )
