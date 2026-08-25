"""Deterministic answer-quality metrics (2026 practice, no LLM judge).

Claim-level faithfulness: decompose the answer into atomic sentences and
verify each against the retrieved context. An answer that cites one source
but asserts five unsupported claims now scores 1/5 — the old citation-count
check scored it perfect.

Answer relevancy (lexical proxy): overlap of content words between question
and answer. A faithful-but-evasive answer ("see policy") scores low even
though it cites sources. This is a proxy; the opt-in LLM judge refines it.
"""
from __future__ import annotations

import re

_STOPWORDS = {
    "the", "a", "an", "is", "are", "was", "were", "be", "been", "to", "of",
    "in", "on", "for", "with", "and", "or", "at", "by", "from", "as", "it",
    "its", "this", "that", "these", "those", "do", "does", "did", "how",
    "what", "when", "which", "who", "whom", "many", "much", "per", "must",
    "can", "may", "i", "we", "you", "my", "our", "their", "if", "then",
}
_WORD_RE = re.compile(r"[a-z0-9%$.]+")
_CLAIM_SPLIT = re.compile(r"(?<=[.!?])\s+|\n+")


def split_claims(answer: str) -> list[str]:
    """Decompose an answer into atomic claims (sentences / bullet items)."""
    if not answer or not answer.strip():
        return []
    parts = []
    for line in answer.splitlines():
        line = line.strip()
        if not line:
            continue
        # Strip markdown bullets / numbering so list items count as claims.
        line = re.sub(r"^[-*•]\s*|^\d+[.)]\s*", "", line)
        parts.extend(p for p in _CLAIM_SPLIT.split(line) if p.strip())
    return [p.strip() for p in parts if len(p.strip()) > 2]


def _content_words(text: str) -> set[str]:
    return {w for w in _WORD_RE.findall(text.lower()) if w not in _STOPWORDS}


def claim_faithfulness(answer: str, context_text: str) -> tuple[float, int, int]:
    """Fraction of answer claims supported by the retrieved context.

    A claim is 'supported' when at least half of its non-stopword tokens
    appear in the context. Returns (score, supported_count, total_claims).
    """
    claims = split_claims(answer)
    if not claims:
        return 0.0, 0, 0
    context_words = _content_words(context_text)
    if not context_words:
        return 0.0, 0, len(claims)

    supported = 0
    for claim in claims:
        words = _content_words(claim)
        if not words:
            continue
        overlap = len(words & context_words) / len(words)
        if overlap >= 0.5:
            supported += 1
    return round(supported / len(claims), 4), supported, len(claims)


def answer_relevancy(question: str, answer: str) -> float:
    """Content-word overlap between question and answer (0..1).

    Lexical proxy for RAGAS answer-relevancy: catches evasive or off-topic
    answers that are still perfectly grounded.
    """
    q_words = _content_words(question)
    if not q_words:
        return 0.0
    a_words = _content_words(answer)
    if not a_words:
        return 0.0
    overlap = q_words & a_words
    return round(len(overlap) / len(q_words), 4)


def refusal_detected(answer: str) -> bool:
    """Heuristic: did the model decline rather than fabricate?

    Used for unanswerable stratum entries where the correct behavior is to
    say the information is not available instead of inventing an answer.
    """
    if not answer.strip():
        return True  # empty answer counts as declining
    lowered = answer.lower()
    refusal_patterns = (
        "not available", "no information", "not found", "cannot find",
        "couldn't find", "could not find", "don't have", "do not have",
        "not specified", "not covered", "no record", "unable to",
        "doesn't mention", "does not mention", "not mentioned",
        "isn't documented", "not documented", "no data",
    )
    return any(p in lowered for p in refusal_patterns)
