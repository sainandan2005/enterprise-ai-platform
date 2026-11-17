"""Regression gate: run the benchmark and compare against a recorded baseline.

Usage:
    python scripts/eval_gate.py                     # compare only (default)
    python scripts/eval_gate.py --update-baseline   # accept current metrics
    python scripts/eval_gate.py --check-only        # explicit alias for default
    python scripts/eval_gate.py --metrics-file run.json   # gate a recorded run

The recorded-run form needs no database, vector store, or model: it accepts a
payload shaped like the baseline (``metrics`` plus ``dataset_hash`` and
``config_fingerprint``) so the comparison logic can be gated in plain CI.

The baseline lives in backend/tests/evaluation/baseline.json (versioned in git).
It is only written with --update-baseline, on the pinned production stack.
A dataset or model-config change invalidates the baseline instead of being
silently compared against stale numbers.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

# Allow running from anywhere: make backend/ importable as the app root.
BACKEND_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND_ROOT))

from app.evaluation.gate import (  # noqa: E402
    baseline_document,
    check_compatibility,
    check_populations,
    compare_metrics,
    load_baseline,
    save_baseline,
)

BASELINE_PATH = BACKEND_ROOT / "tests" / "evaluation" / "baseline.json"


async def run_eval():
    from app.database import async_session_factory, init_db
    from app.evaluation.service import EvaluationService
    from app.services import Container

    await init_db()
    container = Container()
    async with async_session_factory() as db:
        service = EvaluationService(container.retrieval, llm=container.llm)
        return await service.run(db, name="ci-gate")


async def run_trajectory() -> dict:
    from app.agents import OrchestrationAgent
    from app.evaluation.service import load_dataset
    from app.evaluation.trajectory import evaluate_trajectory
    from app.tools.llm import LLMFactory

    agent = OrchestrationAgent(LLMFactory.create(), None, None, None)
    report = await evaluate_trajectory(agent, load_dataset())
    return report.to_dict()


def load_recorded_run(path: Path) -> tuple[dict, dict]:
    """Read a metrics payload without touching live infrastructure."""
    payload = json.loads(path.read_text(encoding="utf-8"))
    metrics = payload.get("metrics")
    if not isinstance(metrics, dict):
        raise SystemExit(
            f"{path} has no 'metrics' object; a recorded run must look like the baseline"
        )
    config = {
        "dataset_hash": payload.get("dataset_hash"),
        "config_fingerprint": payload.get("config_fingerprint"),
    }
    return metrics, config


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check-only", action="store_true",
                        help="compare only; never write the baseline (default)")
    parser.add_argument("--update-baseline", action="store_true",
                        help="accept the current run as the new baseline")
    parser.add_argument("--metrics-file", type=Path, default=None,
                        help="gate a recorded metrics payload instead of running the stack")
    args = parser.parse_args(argv)

    if args.metrics_file and args.update_baseline:
        parser.error("--metrics-file cannot write the baseline; run the stack with --update-baseline")

    if args.metrics_file:
        metrics, config = load_recorded_run(args.metrics_file)
        print(f"Replaying recorded run {args.metrics_file}")
    else:
        run = asyncio.run(run_eval())
        trajectory = asyncio.run(run_trajectory())
        metrics = {**run.metrics, **trajectory}
        config = run.config
    print(json.dumps(metrics, indent=2, sort_keys=True))

    population_failures = check_populations(metrics)
    if population_failures:
        print("\nEVAL GATE FAILED — the run did not exercise every population:")
        for failure in population_failures:
            print(failure)
        return 1

    baseline = load_baseline(BASELINE_PATH)
    if args.update_baseline or (baseline is None and not args.metrics_file):
        document = baseline_document(
            metrics, config, datetime.now(timezone.utc).isoformat(),
        )
        save_baseline(BASELINE_PATH, document)
        print(f"\nBaseline {'updated' if baseline else 'created'} at {BASELINE_PATH}")
        return 0

    if baseline is None:
        print(
            "\nEVAL GATE FAILED — no baseline to compare against; "
            "record one on the pinned stack with --update-baseline"
        )
        return 1

    failures: list[str] = []
    if "metrics" not in baseline:
        failures.append(
            "  baseline uses the old flat format and cannot be trusted; "
            "regenerate it with --update-baseline"
        )
    else:
        failures.extend(check_compatibility(config, baseline))
        failures.extend(compare_metrics(metrics, baseline["metrics"]))

    if failures:
        print("\nEVAL GATE FAILED — regression or incompatibility:")
        for failure in failures:
            print(failure)
        return 1

    print("\nEVAL GATE PASSED — no gated metric moved beyond its tolerance.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
