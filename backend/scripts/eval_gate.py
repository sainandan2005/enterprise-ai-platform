"""Regression gate: run the benchmark and compare against a recorded baseline.

Usage:
    python scripts/eval_gate.py                     # compare only (default)
    python scripts/eval_gate.py --update-baseline   # accept current metrics
    python scripts/eval_gate.py --check-only        # explicit alias for default
    python scripts/eval_gate.py --repeats 3         # average three live runs
    python scripts/eval_gate.py --metrics-file run.json   # gate a recorded run
    python scripts/eval_gate.py --metrics-file a.json --metrics-file b.json

Repeating matters because answer and tool metrics move by up to ~0.05 between
identical runs on the pinned stack — wider than their gate tolerances. The
gate averages the repeats before comparing, so a single noisy run cannot fail
the build and cannot hide a regression either.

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
    average_runs,
    baseline_document,
    check_compatibility,
    check_populations,
    check_schema,
    compare_metrics,
    load_baseline,
    save_baseline,
)

BASELINE_PATH = BACKEND_ROOT / "tests" / "evaluation" / "baseline.json"


async def run_benchmark(repeats: int = 1) -> list[tuple[dict, dict, str]]:
    """Run the benchmark ``repeats`` times and return (metrics, config, run id).

    Everything runs inside one event loop: the DB engine and its connections are
    bound to the loop that created them, so calling ``asyncio.run`` per repeat
    (the first version did) fails on the second run with a closed socket.
    """
    from app.agents import OrchestrationAgent
    from app.database import async_session_factory, init_db
    from app.evaluation.metrics import add_usage_metrics
    from app.evaluation.service import EvaluationService, load_dataset
    from app.evaluation.trajectory import evaluate_trajectory
    from app.services import Container
    from app.tools.llm import LLMFactory, usage_delta, usage_meter

    await init_db()
    container = Container()
    dataset = load_dataset()
    agent = OrchestrationAgent(LLMFactory.create(), None, None, None)

    results: list[tuple[dict, dict, str]] = []
    async with async_session_factory() as db:
        for index in range(repeats):
            service = EvaluationService(
                container.retrieval, llm=container.llm,
                judge_llm=getattr(container, "judge_llm", None),
            )
            run = await service.run(db, name="ci-gate")
            # The trajectory planner calls the LLM too. Its tokens belong to the
            # run's cost, or the next --repeats plan is budgeted from half of it.
            before_trajectory = usage_meter.snapshot()
            trajectory = await evaluate_trajectory(agent, dataset)
            metrics = {**run.metrics, **trajectory.to_dict()}
            add_usage_metrics(
                metrics,
                usage_delta(before_trajectory, usage_meter.snapshot()),
                len(dataset),
            )
            results.append((metrics, run.config, str(run.id)))
            print(f"Completed live run {index + 1}/{repeats} ({run.id})")
    return results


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
    parser.add_argument("--metrics-file", type=Path, action="append", default=None,
                        help="gate recorded metrics payload(s) instead of running the stack; "
                             "pass it more than once to average repeats")
    parser.add_argument("--repeats", type=int, default=1,
                        help="run the benchmark N times and gate the average (default 1)")
    args = parser.parse_args(argv)

    if args.repeats < 1:
        parser.error("--repeats must be at least 1")
    if args.metrics_file and args.update_baseline:
        parser.error("--metrics-file cannot write the baseline; run the stack with --update-baseline")
    if args.metrics_file and args.repeats != 1:
        parser.error("--metrics-file already implies its own runs; do not combine it with --repeats")

    if args.metrics_file:
        loaded = [load_recorded_run(path) for path in args.metrics_file]
        print(f"Replaying {len(loaded)} recorded run(s)")
        labels = [path.name for path in args.metrics_file]
    else:
        live = asyncio.run(run_benchmark(args.repeats))
        loaded = [(metrics, config) for metrics, config, _ in live]
        labels = [f"run {index + 1} ({run_id})" for index, (_, _, run_id) in enumerate(live)]

    configs = [config for _, config in loaded]
    for other in configs[1:]:
        if (other.get("config_fingerprint") != configs[0].get("config_fingerprint")
                or other.get("dataset_hash") != configs[0].get("dataset_hash")):
            print("\nEVAL GATE FAILED — the runs disagree on config or dataset:")
            print(f"  {configs[0]}")
            print(f"  {other}")
            return 1

    metrics = average_runs([metrics for metrics, _ in loaded])
    config = configs[0]
    if len(loaded) > 1:
        print(f"Averaged {len(loaded)} runs: {', '.join(labels)}")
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
            repeats=len(loaded),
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
        failures.extend(check_schema(metrics, baseline.get("metrics", {})))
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
