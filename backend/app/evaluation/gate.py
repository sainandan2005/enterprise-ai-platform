"""Deterministic merge gate for evaluation metrics.

Kept separate from the CLI so the comparison rules are unit-testable without
a database, a model, or a benchmark run.

Policy:
* every gated metric must be present in both baseline and current metrics
  (silently skipping missing keys is how a gate stops gating)
* each metric has its own tolerance
* a few metrics have absolute safety floors
* metrics where higher is worse are compared in the opposite direction
* the baseline is only written when explicitly requested
"""
from __future__ import annotations

import json
from pathlib import Path

# Allowed drop (or rise, for higher-is-worse metrics) before failing.
POLICY: dict[str, float] = {
    "recall_at_8": 0.03,
    "mrr": 0.03,
    "ndcg_at_8": 0.03,
    "chunk_recall_at_8": 0.03,
    "chunk_precision_at_8": 0.03,
    "answer_correctness": 0.03,
    "claim_faithfulness": 0.03,
    "citation_coverage": 0.03,
    "refusal_correctness": 0.05,
    "false_refusal_rate": 0.02,
    "tool_correctness": 0.03,
    "fr028_unnecessary_tool_rate": 0.02,
}

HIGHER_IS_WORSE = {
    "false_refusal_rate",
    "fr028_unnecessary_tool_rate",
    "potential_hallucination_rate",
}

# Absolute minimums that no tolerance can excuse.
# citation_coverage was floored at 0.15 only because citation parsing was broken
# (fullwidth/narrow-space markers were unreadable) and the baseline measured
# 0.1633. With parsing fixed it measures 0.9898, so the floor is raised to a
# level that actually protects grounding. refusal_correctness is now measured
# (0.875 on the pinned stack) and gets the 0.80 floor planned in D-016.
FLOORS: dict[str, float] = {
    "recall_at_8": 0.60,
    "answer_correctness": 0.50,
    "citation_coverage": 0.80,
    "refusal_correctness": 0.80,
}

REQUIRED_POPULATIONS = (
    "answerable_questions",
    "unanswerable_questions",
    "retrieval_questions",
)


def compare_metrics(current: dict, baseline: dict) -> list[str]:
    """Return human-readable failures; an empty list means the gate passes."""
    failures: list[str] = []
    for metric, tolerance in POLICY.items():
        base_value = baseline.get(metric)
        cur_value = current.get(metric)
        if base_value is None or cur_value is None:
            failures.append(f"  {metric}: missing from {'baseline' if base_value is None else 'current run'}")
            continue
        if metric in HIGHER_IS_WORSE:
            if cur_value > base_value + tolerance:
                failures.append(
                    f"  {metric}: {cur_value} > baseline {base_value} "
                    f"(rise of {round(cur_value - base_value, 4)} > tolerance {tolerance})"
                )
        elif cur_value < base_value - tolerance:
            failures.append(
                f"  {metric}: {cur_value} < baseline {base_value} "
                f"(drop of {round(base_value - cur_value, 4)} > tolerance {tolerance})"
            )

    for metric, floor in FLOORS.items():
        cur_value = current.get(metric)
        if cur_value is None:
            continue
        if metric in HIGHER_IS_WORSE:
            if cur_value > floor:
                failures.append(f"  {metric}: {cur_value} above maximum {floor}")
        elif cur_value < floor:
            failures.append(f"  {metric}: {cur_value} below floor {floor}")

    return failures


def check_populations(metrics: dict) -> list[str]:
    failures = []
    for key in REQUIRED_POPULATIONS:
        value = metrics.get(key)
        if not isinstance(value, int) or value <= 0:
            failures.append(f"  {key}: expected a positive count, got {value!r}")

    # A failed generation leaves an empty answer, which scores as a refusal and
    # drags every answer metric with it. A run like that must never be compared,
    # and must never become the baseline: it happened on 2026-11-17 and wrote a
    # baseline with 55/57 empty answers.
    failed = metrics.get("answer_generation_failures")
    if isinstance(failed, int) and failed > 0:
        failures.append(
            f"  answer_generation_failures: {failed} answers failed to generate; "
            "answer, abstention and refusal metrics are not comparable"
        )
    return failures


def check_compatibility(config: dict, baseline: dict) -> list[str]:
    """Fail loudly when a baseline belongs to a different dataset or stack."""
    failures = []
    if baseline.get("dataset_hash") != config.get("dataset_hash"):
        failures.append(
            "  dataset changed since the baseline was recorded; "
            "regenerate it with --update-baseline on the pinned stack"
        )
    if baseline.get("config_fingerprint") != config.get("config_fingerprint"):
        failures.append(
            "  model/retrieval configuration differs from the baseline; "
            "model sweeps must not be compared to the pinned-stack baseline"
        )
    return failures


def baseline_document(metrics: dict, config: dict, created_at: str) -> dict:
    return {
        "dataset_version": config.get("dataset_version"),
        "dataset_hash": config.get("dataset_hash"),
        "config_fingerprint": config.get("config_fingerprint"),
        "config": config,
        "created_at": created_at,
        "metrics": metrics,
    }


def load_baseline(path: Path) -> dict | None:
    if not path.exists():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def save_baseline(path: Path, document: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(document, indent=2, sort_keys=True), encoding="utf-8")
