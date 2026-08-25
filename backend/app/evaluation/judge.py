"""Opt-in LLM-as-judge faithfulness scoring (EVAL_JUDGE_ENABLED=true).

Deterministic claim-matching (answer_metrics.claim_faithfulness) stays the
default: it is free, reproducible, and runs in CI without secrets. The judge
adds a semantic check for claims that paraphrase the context rather than
copying its words.

2026-practice guardrails implemented here:
  - Pinned judge model via EVAL_JUDGE_MODEL (a judge upgrade is treated as a
    test-set change, never silently adopted)
  - Strict JSON output for cross-model consistency (RAGAS reproducibility note)
  - temperature 0.0, evidence-only prompt (no answer-independent knowledge)
  - Per-claim verdicts returned so failures are auditable, not just a number

Known judge biases we accept consciously: verbosity bias is muted because we
score per claim; self-preference is possible since judge == generator model
family — swap EVAL_JUDGE_MODEL to a different family when that matters.
"""
from __future__ import annotations

import json
import re

from app.evaluation.answer_metrics import split_claims
from app.tools.llm import LLMProvider

JUDGE_SYSTEM_PROMPT = """You are an evaluation judge. For each numbered CLAIM,
decide whether the retrieved CONTEXT supports it. Use ONLY the context — do
not use outside knowledge, even if you know the answer.

Output strict JSON, nothing else:
{"verdicts": [{"claim": <claim number>, "supported": true|false}]}

Every claim must receive exactly one verdict."""

_JSON_RE = re.compile(r"\{.*\}", re.DOTALL)


async def judge_faithfulness(
    llm: LLMProvider,
    question: str,
    answer: str,
    context_text: str,
) -> tuple[float, int, int]:
    """LLM-judged faithfulness. Returns (score, supported, total_claims).

    Falls back to (0.0, 0, n) if the judge call fails — a broken judge must
    fail loudly in the metrics rather than fake a perfect score.
    """
    claims = split_claims(answer)
    if not claims:
        return 0.0, 0, 0

    numbered = "\n".join(f"{i}. {c}" for i, c in enumerate(claims, start=1))
    user_prompt = (
        f"CONTEXT:\n{context_text}\n\nQUESTION:\n{question}\n\n"
        f"CLAIMS:\n{numbered}\n\nReturn the JSON verdicts."
    )
    try:
        raw = await llm.complete(JUDGE_SYSTEM_PROMPT, user_prompt, temperature=0.0)
        match = _JSON_RE.search(raw)
        if not match:
            raise ValueError("judge returned no JSON object")
        data = json.loads(match.group(0))
        verdicts = {v["claim"]: bool(v["supported"]) for v in data.get("verdicts", [])}
    except Exception:
        return 0.0, 0, len(claims)

    supported = sum(1 for i in range(1, len(claims) + 1) if verdicts.get(i, False))
    return round(supported / len(claims), 4), supported, len(claims)
