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

from app.evaluation.metrics import SCHEMA_VERSION

# Allowed drop (or rise, for higher-is-worse metrics) before failing.
# Only metrics that are stable enough to distinguish signal from noise are
# gated. hit_at_1/3 are deterministic given the index, so they gate; the answer-
# derived additions (citation_precision/recall, exact_plan_match) and the
# operational ones (latency, token_cost) are reported and recorded in the
# baseline but not gated, because a 0.05 swing there is normal run-to-run noise.
POLICY: dict[str, float] = {
    "recall_at_8": 0.03,
    "hit_at_1": 0.03,
    "hit_at_3": 0.03,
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


def check_schema(current: dict, baseline: dict) -> list[str]:
    """Refuse to compare payloads of different shapes.

    Only gated metrics are compared by value, so without this check a baseline
    recorded before a metric existed would keep passing while the new metric
    went unmeasured.
    """
    failures = []
    version = current.get("schema_version")
    if version != SCHEMA_VERSION:
        failures.append(
            f"  schema_version: run reports {version!r}, this gate expects {SCHEMA_VERSION}"
        )
    base_version = baseline.get("schema_version")
    if base_version != version:
        failures.append(
            f"  schema_version: baseline recorded under {base_version!r}, "
            f"run under {version!r}; regenerate the baseline with --update-baseline"
        )
    return failures


def _average_value(values: list) -> object:
    """Mean of one metric across runs, keeping counts integral.

    Recurses into the nested ``per_stratum`` block, whose entries are dicts.
    """
    if all(isinstance(value, dict) for value in values):
        keys = set(values[0])
        return {key: _average_value([value[key] for value in values])
                for key in keys}
    if all(isinstance(value, bool) for value in values):
        return values[0]
    if all(isinstance(value, int) for value in values):
        return int(round(sum(values) / len(values)))
    if all(isinstance(value, (int, float)) for value in values):
        return round(sum(values) / len(values), 4)
    if all(value == values[0] for value in values):
        return values[0]
    raise ValueError(f"run values disagree and cannot be averaged: {values!r}")


def average_runs(runs: list[dict]) -> dict:
    """Average repeated runs so noise stops looking like a regression.

    Answer and tool metrics move by up to ~0.05 between identical runs on the
    pinned stack, which is wider than their tolerances. Averaging N runs shrinks
    that spread; population counts must match, because averaging two runs that
    scored different questions would be meaningless.
    """
    if not runs:
        raise ValueError("average_runs needs at least one run")
    if len(runs) == 1:
        return dict(runs[0])

    for key in REQUIRED_POPULATIONS:
        counts = {run.get(key) for run in runs}
        if len(counts) > 1:
            raise ValueError(
                f"{key} differs across runs ({sorted(counts)}); "
                "only comparable runs can be averaged"
            )

    keys = set(runs[0])
    for run in runs[1:]:
        if set(run) != keys:
            raise ValueError("runs must report the same metric keys to be averaged")

    return {key: _average_value([run[key] for run in runs]) for key in keys}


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


def baseline_document(metrics: dict, config: dict, created_at: str,
                      repeats: int = 1) -> dict:
    return {
        "schema_version": metrics.get("schema_version"),
        "repeats": repeats,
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
