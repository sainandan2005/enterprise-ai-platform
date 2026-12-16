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


def parse_verdicts(raw: str, claim_count: int) -> dict[int, bool]:
    """Parse a judge reply into ``{claim_number: supported}``.

    Raises ValueError when the reply is missing, malformed, or does not cover
    every claim. A partial reply is not a lower score — it is a failed judge
    call — so the caller records the failure rather than averaging a zero.
    """
    match = _JSON_RE.search(raw or "")
    if not match:
        raise ValueError("judge returned no JSON object")
    try:
        data = json.loads(match.group(0))
    except json.JSONDecodeError as exc:
        raise ValueError(f"judge returned invalid JSON: {exc}") from exc
    if not isinstance(data, dict) or not isinstance(data.get("verdicts"), list):
        raise ValueError('judge response must be {"verdicts": [...]}')

    verdicts: dict[int, bool] = {}
    for item in data["verdicts"]:
        if not isinstance(item, dict) or "claim" not in item or "supported" not in item:
            raise ValueError("judge verdict must contain claim and supported")
        try:
            claim = int(item["claim"])
        except (TypeError, ValueError) as exc:
            raise ValueError(f"judge verdict has non-integer claim: {item['claim']!r}") from exc
        if claim in verdicts:
            raise ValueError(f"judge returned duplicate verdict for claim {claim}")
        verdicts[claim] = bool(item["supported"])

    expected = set(range(1, claim_count + 1))
    missing = sorted(expected - set(verdicts))
    if missing:
        raise ValueError(f"judge omitted verdicts for claim(s) {missing}")
    unknown = sorted(set(verdicts) - expected)
    if unknown:
        raise ValueError(f"judge returned verdict(s) for unknown claim(s) {unknown}")
    return verdicts


async def judge_faithfulness(
    llm: LLMProvider,
    question: str,
    answer: str,
    context_text: str,
) -> tuple[float, int, int]:
    """LLM-judged faithfulness. Returns (score, supported, total_claims).

    Raises if the judge call fails or returns an unusable reply. The evaluation
    service records that as a judge error and omits the score, so a broken
    judge can neither fake a perfect score nor be averaged as a real zero.
    """
    claims = split_claims(answer)
    if not claims:
        return 0.0, 0, 0

    numbered = "\n".join(f"{i}. {c}" for i, c in enumerate(claims, start=1))
    user_prompt = (
        f"CONTEXT:\n{context_text}\n\nQUESTION:\n{question}\n\n"
        f"CLAIMS:\n{numbered}\n\nReturn the JSON verdicts."
    )
    raw = await llm.complete(JUDGE_SYSTEM_PROMPT, user_prompt, temperature=0.0)
    verdicts = parse_verdicts(raw, len(claims))

    supported = sum(1 for i in range(1, len(claims) + 1) if verdicts.get(i, False))
    return round(supported / len(claims), 4), supported, len(claims)
