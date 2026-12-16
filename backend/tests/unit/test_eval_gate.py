"""Unit tests for the deterministic evaluation gate policy."""
import hashlib
import json
import subprocess
import sys
from pathlib import Path

from app.evaluation.gate import (
    FLOORS,
    POLICY,
    average_runs,
    check_compatibility,
    check_populations,
    check_schema,
    compare_metrics,
)
from app.evaluation.metrics import SCHEMA_VERSION
from app.evaluation.service import DATASET_PATH, _fingerprint, dataset_hash

BACKEND_ROOT = Path(__file__).resolve().parents[2]
GATE_SCRIPT = BACKEND_ROOT / "scripts" / "eval_gate.py"
BASELINE_PATH = BACKEND_ROOT / "tests" / "evaluation" / "baseline.json"


def _metrics(**overrides) -> dict:
    values = {metric: 0.90 for metric in POLICY}
    values["false_refusal_rate"] = 0.05
    values["fr028_unnecessary_tool_rate"] = 0.05
    values.update(overrides)
    return values


def test_identical_metrics_pass():
    assert compare_metrics(_metrics(), _metrics()) == []


def _run(**overrides) -> dict:
    metrics = {
        "schema_version": SCHEMA_VERSION,
        "answerable_questions": 49,
        "unanswerable_questions": 8,
        "retrieval_questions": 49,
        "answer_generation_failures": 0,
        "per_stratum": {"single_fact": {"n": 32, "answer_correctness": 0.90}},
    }
    metrics.update(_metrics(**overrides))
    return metrics


class TestAveragingRepeatedRuns:
    """Answer and tool metrics swing ~0.05 between identical runs."""

    def test_averages_noisy_metrics(self):
        low = _run(answer_correctness=0.88, tool_correctness=0.80)
        high = _run(answer_correctness=0.94, tool_correctness=0.90)
        averaged = average_runs([low, high])
        assert averaged["answer_correctness"] == 0.91
        assert averaged["tool_correctness"] == 0.85

    def test_population_counts_stay_integers(self):
        averaged = average_runs([_run(), _run()])
        assert averaged["answerable_questions"] == 49
        assert isinstance(averaged["answerable_questions"], int)

    def test_averages_per_stratum_entries(self):
        first = _run()
        second = _run()
        second["per_stratum"] = {"single_fact": {"n": 32, "answer_correctness": 0.80}}
        averaged = average_runs([first, second])
        assert averaged["per_stratum"]["single_fact"]["answer_correctness"] == 0.85

    def test_refuses_to_average_runs_that_scored_different_populations(self):
        import pytest

        other = _run()
        other["answerable_questions"] = 48
        with pytest.raises(ValueError, match="answerable_questions"):
            average_runs([_run(), other])

    def test_refuses_mismatched_metric_keys(self):
        import pytest

        other = _run()
        del other["mrr"]
        with pytest.raises(ValueError, match="same metric keys"):
            average_runs([_run(), other])

    def test_single_run_is_returned_unchanged(self):
        run = _run()
        assert average_runs([run]) == run


def test_schema_version_mismatch_fails_the_gate():
    failures = check_schema(_run(schema_version=SCHEMA_VERSION - 1),
                            _run(schema_version=SCHEMA_VERSION - 1))
    assert any("schema_version" in failure for failure in failures)


def test_baseline_recorded_under_another_schema_fails():
    failures = check_schema(_run(), _run(schema_version=SCHEMA_VERSION - 1))
    assert any("regenerate the baseline" in failure for failure in failures)


def test_matching_schema_passes():
    assert check_schema(_run(), _run()) == []


def test_drop_within_tolerance_passes():
    current = _metrics(recall_at_8=0.88)  # 0.02 drop, tolerance 0.03
    assert compare_metrics(current, _metrics()) == []


def test_drop_beyond_tolerance_fails():
    failures = compare_metrics(_metrics(recall_at_8=0.80), _metrics())
    assert any("recall_at_8" in failure for failure in failures)


def test_rise_in_bad_metric_fails():
    failures = compare_metrics(_metrics(false_refusal_rate=0.10), _metrics())
    assert any("false_refusal_rate" in failure for failure in failures)


def test_missing_metric_fails_instead_of_skipping():
    current = _metrics()
    del current["mrr"]
    failures = compare_metrics(current, _metrics())
    assert any("mrr" in failure and "missing" in failure for failure in failures)


def test_absolute_floor_cannot_be_excused_by_tolerance():
    baseline = _metrics(recall_at_8=0.55)
    current = _metrics(recall_at_8=0.55)
    failures = compare_metrics(current, baseline)
    assert any("below floor" in failure for failure in failures)
    assert FLOORS["recall_at_8"] == 0.6


def test_populations_must_be_non_empty():
    assert check_populations({
        "answerable_questions": 49,
        "unanswerable_questions": 8,
        "retrieval_questions": 49,
    }) == []
    failures = check_populations({
        "answerable_questions": 0,
        "unanswerable_questions": 8,
        "retrieval_questions": 0,
    })
    assert len(failures) == 2


def test_failed_generations_invalidate_the_run():
    metrics = {
        "answerable_questions": 49,
        "unanswerable_questions": 8,
        "retrieval_questions": 49,
        "answer_generation_failures": 0,
    }
    assert check_populations(metrics) == []

    failures = check_populations({**metrics, "answer_generation_failures": 55})
    assert any("answer_generation_failures" in failure for failure in failures)


def test_recorded_run_with_failed_generations_fails_the_gate(tmp_path):
    document = json.loads(BASELINE_PATH.read_text(encoding="utf-8"))
    document["metrics"]["answer_generation_failures"] = 55
    recorded = tmp_path / "broken_generation.json"
    recorded.write_text(json.dumps(document), encoding="utf-8")

    result = subprocess.run(
        [sys.executable, str(GATE_SCRIPT), "--metrics-file", str(recorded)],
        cwd=BACKEND_ROOT, capture_output=True, text=True,
    )
    assert result.returncode == 1
    assert "answer_generation_failures" in result.stdout


def test_compatibility_rejects_new_dataset_or_stack():
    config = {"dataset_hash": "abc", "config_fingerprint": "fp1"}
    baseline = {"dataset_hash": "abc", "config_fingerprint": "fp1"}
    assert check_compatibility(config, baseline) == []

    assert check_compatibility(config, {**baseline, "dataset_hash": "old"})
    assert check_compatibility(config, {**baseline, "config_fingerprint": "fp2"})


def test_dataset_hash_is_line_ending_independent():
    """Windows CRLF and Linux LF checkouts must produce one dataset identity."""
    raw = DATASET_PATH.read_bytes()
    canonical = raw.replace(b"\r\n", b"\n").replace(b"\r", b"\n")
    assert dataset_hash() == hashlib.sha256(canonical).hexdigest()


def test_committed_baseline_is_internally_consistent():
    """The reference numbers must still belong to the checked-in dataset/config.

    This baseline predates the evaluation-integrity fixes on this branch and is
    deliberately not re-recorded here (that needs a fresh run on the configured
    stack). The guard proves the dataset hash and config
    fingerprint are self-consistent, so a stale or hand-edited baseline cannot
    silently survive a dataset or config change.
    """
    baseline = json.loads(BASELINE_PATH.read_text(encoding="utf-8"))
    config = dict(baseline["config"])

    assert baseline["dataset_hash"] == config["dataset_hash"] == dataset_hash()

    recorded_fingerprint = config.pop("config_fingerprint")
    assert baseline["config_fingerprint"] == recorded_fingerprint
    assert _fingerprint(config) == recorded_fingerprint
    assert baseline["schema_version"] == baseline["metrics"]["schema_version"] == SCHEMA_VERSION


class TestRecordedRunReplay:
    """The gate must be runnable in CI with no database, vector store, or model."""

    @staticmethod
    def _run(*args: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            [sys.executable, str(GATE_SCRIPT), *args],
            cwd=BACKEND_ROOT,
            capture_output=True,
            text=True,
        )

    @staticmethod
    def _baseline() -> dict:
        return json.loads(BASELINE_PATH.read_text(encoding="utf-8"))

    def test_unchanged_recorded_run_passes(self, tmp_path):
        result = self._run("--metrics-file", str(BASELINE_PATH), "--check-only")
        assert result.returncode == 0, result.stderr + result.stdout
        assert "EVAL GATE PASSED" in result.stdout

    def test_degraded_recorded_run_fails(self, tmp_path):
        document = self._baseline()
        document["metrics"]["recall_at_8"] -= 0.20
        recorded = tmp_path / "degraded.json"
        recorded.write_text(json.dumps(document), encoding="utf-8")

        result = self._run("--metrics-file", str(recorded))
        assert result.returncode == 1
        assert "recall_at_8" in result.stdout

    def test_recorded_run_from_another_stack_is_rejected(self, tmp_path):
        document = self._baseline()
        document["config_fingerprint"] = "different-stack"
        recorded = tmp_path / "other_stack.json"
        recorded.write_text(json.dumps(document), encoding="utf-8")

        result = self._run("--metrics-file", str(recorded))
        assert result.returncode == 1
        assert "configuration differs" in result.stdout

    def test_recorded_run_cannot_write_the_baseline(self, tmp_path):
        result = self._run(
            "--metrics-file", str(BASELINE_PATH), "--update-baseline"
        )
        assert result.returncode == 2
        assert "cannot write the baseline" in result.stderr
