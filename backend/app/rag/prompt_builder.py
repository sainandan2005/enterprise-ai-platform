"""Deterministic prompt construction (SAD section 29).

The prompt builder assembles; it never makes retrieval decisions.
"""
from app.models.schemas import Citation

SYSTEM_PROMPT = """You are the Enterprise AI Platform assistant.

Guidelines:
- Answer using the supplied evidence context whenever available.
- Cite supporting evidence inline using [Source N] references.
- If the context does not contain the answer, say so explicitly — never invent facts.
- Prefer authoritative structured data (SQL results, graph results) over narrative text.
- Be concise, professional, and precise."""


def build_prompt(question: str, context: str, citations: list[Citation],
                 supplementary: str | None = None) -> tuple[str, str]:
    """Return (system_prompt, user_prompt)."""
    user_parts: list[str] = []
    if supplementary:
        user_parts.append(f"STRUCTURED TOOL RESULTS:\n{supplementary}")
    if context:
        user_parts.append(f"EVIDENCE CONTEXT:\n{context}")
    user_parts.append(f"USER QUESTION: {question}")
    return SYSTEM_PROMPT, "\n\n".join(user_parts)
