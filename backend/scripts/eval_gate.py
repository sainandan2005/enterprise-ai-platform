"""Regression gate: run the benchmark and compare against a recorded baseline.

Usage:
    python scripts/eval_gate.py                     # run + compare + update baseline on success
    python scripts/eval_gate.py --check-only        # fail on regression, never rewrite baseline
    python scripts/eval_gate.py --update-baseline   # force-accept current metrics as new baseline

Baseline lives in backend/tests/evaluation/baseline.json (versioned in git).
A metric drop beyond TOLERANCE exits non-zero so CI can fail the build.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

# Allow running from anywhere: make backend/ importable as the app root.
BACKEND_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND_ROOT))

TOLERANCE = 0.05  # a metric may drop up to 5 points before the gate fails
GATED_METRICS = [
    "recall_at_8",
    "mrr",
    "ndcg_at_8",
    "claim_faithfulness",
    "answer_relevancy",
]
BASELINE_PATH = Path(__file__).resolve().parent.parent / "tests" / "evaluation" / "baseline.json"


def load_baseline() -> dict | None:
    if BASELINE_PATH.exists():
        return json.loads(BASELINE_PATH.read_text(encoding="utf-8"))
    return None


def save_baseline(metrics: dict) -> None:
    BASELINE_PATH.parent.mkdir(parents=True, exist_ok=True)
    BASELINE_PATH.write_text(json.dumps(metrics, indent=2, sort_keys=True), encoding="utf-8")


def compare(current: dict, baseline: dict) -> list[str]:
    failures = []
    for metric in GATED_METRICS:
        base_value = baseline.get(metric)
        cur_value = current.get(metric)
        if base_value is None or cur_value is None:
            continue
        if cur_value < base_value - TOLERANCE:
            failures.append(
                f"  {metric}: {cur_value} < baseline {base_value} "
                f"(drop of {round(base_value - cur_value, 4)} > tolerance {TOLERANCE})"
            )
    return failures


async def run_eval() -> dict:
    from app.database import async_session_factory, init_db
    from app.evaluation.service import EvaluationService
    from app.services import Container

    await init_db()
    container = Container()
    async with async_session_factory() as db:
        service = EvaluationService(container.retrieval, llm=container.llm)
        run = await service.run(db, name="ci-gate")
    return run.metrics


async def run_trajectory() -> dict:
    from app.agents import OrchestrationAgent
    from app.evaluation.service import load_dataset
    from app.evaluation.trajectory import evaluate_trajectory
    from app.tools.llm import LLMFactory

    agent = OrchestrationAgent(LLMFactory.create(), None, None, None)
    report = await evaluate_trajectory(agent, load_dataset())
    return report.to_dict()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check-only", action="store_true", help="never write the baseline")
    parser.add_argument("--update-baseline", action="store_true", help="force-accept current metrics")
    args = parser.parse_args()

    metrics = asyncio.run(run_eval())
    trajectory = asyncio.run(run_trajectory())
    combined = {**metrics, **trajectory}
    print(json.dumps(combined, indent=2, sort_keys=True))

    baseline = load_baseline()
    if baseline is None or args.update_baseline:
        save_baseline(combined)
        print(f"\nBaseline {'updated' if baseline else 'created'} at {BASELINE_PATH}")
        return 0

    failures = compare(combined, baseline)
    if failures:
        print("\nEVAL GATE FAILED — regression beyond tolerance:")
        for failure in failures:
            print(failure)
        return 1

    if not args.check_only:
        save_baseline(combined)

    print("\nEVAL GATE PASSED — no metric dropped beyond tolerance.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
