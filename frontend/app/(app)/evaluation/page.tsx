"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import { Button } from "@/components/ui/Button";
import { Badge, statusTone } from "@/components/ui/Badge";
import { Card, CardHeader } from "@/components/ui/Card";
import { Input, Select, Textarea } from "@/components/ui/Input";
import { Modal } from "@/components/ui/Modal";
import { Table, EmptyState, ErrorBanner, Spinner } from "@/components/ui/Table";
import {
  fetchBenchmarks,
  fetchEvaluationResults,
  runEvaluation,
  ApiError,
} from "@/lib/api-client";
import type {
  BenchmarkReport,
  EvaluationMetric,
  EvaluationRun,
} from "@/lib/types";
import { formatDateTime, formatNumber, formatPercent, formatRelativeTime } from "@/lib/format";

/**
 * /(app)/evaluation — benchmark and evaluation dashboard.
 *
 * - Run benchmark suites against one or more retrieval strategies.
 * - Compare strategies side by side (union of metric names, one column per run).
 * - Inspect evaluation results history and historical benchmark reports.
 */

const SUITES = ["retrieval-quality", "rag-benchmark", "latency", "custom"];
const STRATEGIES = ["hybrid", "vector"];

// Page-local helper: a page module may only export its default component and
// route metadata, so this stays unexported (next build rejects extra exports).
function formatMetricValue(name: string, value: number): string {
  if (
    name.endsWith("_questions") ||
    name.endsWith("_failures") ||
    name.endsWith("_count") ||
    name === "dataset_version" ||
    name === "n" ||
    name === "relevant_chunks" ||
    name === "retrieved_chunks"
  ) {
    return formatNumber(value);
  }
  if (name === "avg_tools_per_query" || name === "chunk_ndcg_at_8" || name.endsWith("_ms")) {
    return value.toFixed(2);
  }
  return formatPercent(value);
}

function normalizeMetrics(
  metrics: EvaluationRun["metrics"],
): Record<string, number> {
  if (!metrics) return {};
  if (Array.isArray(metrics)) {
    return Object.fromEntries(
      metrics
        .filter((m): m is EvaluationMetric => !!m && typeof m.name === "string")
        .map((m) => [m.name, Number(m.value)]),
    );
  }
  // Skip nested objects (e.g. per_stratum scorecard) — only flat numbers are
  // renderable in the comparison table.
  return Object.fromEntries(
    Object.entries(metrics)
      .filter(([, value]) => typeof value === "number" && Number.isFinite(value as number))
      .map(([key, value]) => [key, Number(value)]),
  );
}

export default function EvaluationPage() {
  const [runs, setRuns] = useState<EvaluationRun[] | null>(null);
  const [benchmarks, setBenchmarks] = useState<BenchmarkReport[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [forbidden, setForbidden] = useState(false);

  const [runModalOpen, setRunModalOpen] = useState(false);
  const [suite, setSuite] = useState(SUITES[0]);
  const [selectedStrategies, setSelectedStrategies] = useState<string[]>([STRATEGIES[0]]);
  const [customSuite, setCustomSuite] = useState("");
  const [description, setDescription] = useState("");
  const [running, setRunning] = useState(false);
  const [runError, setRunError] = useState<string | null>(null);

  const [compareIds, setCompareIds] = useState<string[]>([]);

  const load = useCallback(async () => {
    setError(null);
    setForbidden(false);
    try {
      const [resultsResult, benchmarkResult] = await Promise.allSettled([
        fetchEvaluationResults(),
        fetchBenchmarks(),
      ]);
      const forbiddenResult = [resultsResult, benchmarkResult].some(
        (result) =>
          result.status === "rejected" &&
          result.reason instanceof ApiError &&
          result.reason.status === 403,
      );
      if (forbiddenResult) {
        setForbidden(true);
        setError("Evaluation is available to Administrator and Engineering roles only.");
        return;
      }
      if (resultsResult.status === "fulfilled") {
        setRuns(resultsResult.value.runs ?? []);
      }
      if (benchmarkResult.status === "fulfilled") {
        setBenchmarks(benchmarkResult.value.benchmarks ?? []);
      }
      if (
        resultsResult.status === "rejected" &&
        benchmarkResult.status === "rejected"
      ) {
        setError("Unable to reach the evaluation API.");
      }
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to load evaluation data.");
    }
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  function toggleStrategy(strategy: string) {
    setSelectedStrategies((prev) =>
      prev.includes(strategy)
        ? prev.filter((s) => s !== strategy)
        : [...prev, strategy],
    );
  }

  function toggleCompare(runId: string) {
    setCompareIds((prev) =>
      prev.includes(runId)
        ? prev.filter((id) => id !== runId)
        : [...prev.slice(-3), runId],
    );
  }

  async function handleRun() {
    setRunError(null);
    setRunning(true);
    try {
      const strats = selectedStrategies.length ? selectedStrategies : [STRATEGIES[0]];
      for (const strat of strats) {
        await runEvaluation({
          suite: suite === "custom" ? customSuite.trim() || "custom" : suite,
          strategies: [strat],
          description: description.trim() || undefined,
        });
      }
      setRunModalOpen(false);
      setDescription("");
      await load();
    } catch (err) {
      setRunError(err instanceof ApiError ? err.message : "Failed to start evaluation.");
    } finally {
      setRunning(false);
    }
  }

  const comparedRuns = useMemo(
    () => (runs ?? []).filter((run) => compareIds.includes(run.id)),
    [runs, compareIds],
  );

  const comparisonMetrics = useMemo(() => {
    const names = new Set<string>();
    for (const run of comparedRuns) {
      Object.keys(normalizeMetrics(run.metrics)).forEach((name) => names.add(name));
    }
    return Array.from(names).sort();
  }, [comparedRuns]);

  if (forbidden) {
    return (
      <div className="flex flex-col gap-8">
        <div className="flex flex-col gap-2">
          <span className="eyebrow">Evaluation</span>
          <h1 className="display-lg">Evaluation is restricted.</h1>
          <p className="max-w-xl text-sm leading-5 tracking-body-sm text-body">
            This dashboard is available to Administrator and Engineering roles.
          </p>
        </div>
        {error && <ErrorBanner message={error} onRetry={load} />}
      </div>
    );
  }

  return (
    <div className="flex flex-col gap-8">
      <div className="flex items-end justify-between gap-4">
        <div className="flex flex-col gap-2">
          <span className="eyebrow">Evaluation</span>
          <h1 className="display-lg">Measure retrieval quality.</h1>
          <p className="max-w-xl text-sm leading-5 tracking-body-sm text-body">
            Run benchmark suites, compare retrieval strategies, and review
            historical evaluation reports.
          </p>
        </div>
        <Button variant="primary-sm" onClick={() => setRunModalOpen(true)}>
          Run evaluation
        </Button>
      </div>

      {error && <ErrorBanner message={error} onRetry={load} />}

      {/* ─── Strategy comparison ─── */}
      {comparedRuns.length > 1 && (
        <Card level={2} padded={false}>
          <div className="px-6 pt-6">
            <CardHeader
              title="Strategy comparison."
              description={`${comparedRuns.length} runs selected. Select rows below to change.`}
            />
          </div>
          <Table>
            <thead>
              <tr>
                <th>Metric</th>
                {comparedRuns.map((run) => (
                  <th key={run.id}>
                    {(run.strategy ?? run.name ?? run.id).toUpperCase()}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {comparisonMetrics.map((metricName) => (
                <tr key={metricName}>
                  <td className="font-medium">{metricName}</td>
                  {comparedRuns.map((run) => {
                    const value = normalizeMetrics(run.metrics)[metricName];
                    return (
                      <td key={run.id}>
                        {value !== undefined ? formatMetricValue(metricName, value) : "—"}
                      </td>
                    );
                  })}
                </tr>
              ))}
            </tbody>
          </Table>
        </Card>
      )}

      {/* ─── Evaluation runs ─── */}
      <section className="flex flex-col gap-4">
        <div className="flex items-baseline justify-between">
          <h2 className="display-sm">Evaluation results.</h2>
          <span className="caption-mono">
            compare: {compareIds.length}/4 selected
          </span>
        </div>
        <Card level={2} padded={false}>
          {runs === null ? (
            <Spinner label="Loading evaluation results…" />
          ) : runs.length === 0 ? (
            <div className="p-6">
              <EmptyState
                title="No evaluation runs yet."
                description="Run your first benchmark suite to compare retrieval strategies."
                action={
                  <Button variant="secondary-sm" onClick={() => setRunModalOpen(true)}>
                    Run evaluation
                  </Button>
                }
              />
            </div>
          ) : (
            <Table>
              <thead>
                <tr>
                  <th></th>
                  <th>Suite</th>
                  <th>Strategy</th>
                  <th>Status</th>
                  <th>Top metrics</th>
                  <th>Started</th>
                  <th>Completed</th>
                </tr>
              </thead>
              <tbody>
                {runs.map((run) => {
                  const metrics = normalizeMetrics(run.metrics);
                  const top = Object.entries(metrics).slice(0, 3);
                  return (
                    <tr key={run.id}>
                      <td>
                        <input
                          type="checkbox"
                          aria-label="Select run for comparison"
                          checked={compareIds.includes(run.id)}
                          onChange={() => toggleCompare(run.id)}
                        />
                      </td>
                      <td className="font-medium">{run.suite ?? run.name ?? "—"}</td>
                      <td>
                        <Badge tone="default">{run.strategy ?? "default"}</Badge>
                      </td>
                      <td>
                        <Badge tone={statusTone(run.status)}>
                          {run.status ?? "unknown"}
                        </Badge>
                      </td>
                      <td>
                        {top.length === 0
                          ? "—"
                          : top.map(([name, value]) => `${name} ${formatMetricValue(name, value)}`).join(" · ")}
                      </td>
                      <td>{formatRelativeTime(run.created_at)}</td>
                      <td>{formatDateTime(run.completed_at)}</td>
                    </tr>
                  );
                })}
              </tbody>
            </Table>
          )}
        </Card>
      </section>

      {/* ─── Benchmark reports ─── */}
      <section className="flex flex-col gap-4">
        <h2 className="display-sm">Benchmark reports.</h2>
        {benchmarks === null ? (
          <Spinner label="Loading benchmark reports…" />
        ) : benchmarks.length === 0 ? (
          <EmptyState
            title="No benchmark reports."
            description="Completed evaluation suites publish summary reports here."
          />
        ) : (
          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-3">
            {benchmarks.map((report) => (
              <Card key={report.id} level={2}>
                <div className="flex flex-col gap-2">
                  <span className="eyebrow">
                    {formatDateTime(report.created_at)}
                  </span>
                  <h3 className="display-sm">{report.name ?? `Report ${report.id}`}</h3>
                  {report.summary && (
                    <p className="line-clamp-3 text-sm leading-5 tracking-body-sm text-body">
                      {report.summary}
                    </p>
                  )}
                  {report.results && Object.keys(report.results).length > 0 && (
                    <div className="mt-1 rounded-sm bg-canvas-soft-2 p-3">
                      <pre className="code-text overflow-x-auto text-body">
                        {JSON.stringify(report.results, null, 2).slice(0, 400)}
                      </pre>
                    </div>
                  )}
                </div>
              </Card>
            ))}
          </div>
        )}
      </section>

      {/* ─── Run evaluation modal ─── */}
      <Modal
        open={runModalOpen}
        onClose={() => setRunModalOpen(false)}
        title="Run an evaluation."
        footer={
          <>
            <Button variant="secondary-sm" onClick={() => setRunModalOpen(false)}>
              Cancel
            </Button>
            <Button variant="primary-sm" loading={running} onClick={handleRun}>
              Start run
            </Button>
          </>
        }
      >
        <Select
          label="Benchmark suite"
          name="suite"
          value={suite}
          onChange={(event) => setSuite(event.target.value)}
        >
          {SUITES.map((option) => (
            <option key={option} value={option}>
              {option}
            </option>
          ))}
        </Select>

        {suite === "custom" && (
          <Input
            label="Custom suite name"
            name="custom-suite"
            value={customSuite}
            onChange={(event) => setCustomSuite(event.target.value)}
            placeholder="my-benchmark-suite"
          />
        )}

        <div className="flex flex-col gap-2">
          <span className="text-sm leading-5 tracking-body-sm font-medium text-ink">
            Retrieval strategies
          </span>
          <div className="flex flex-wrap gap-2">
            {STRATEGIES.map((strategy) => {
              const active = selectedStrategies.includes(strategy);
              return (
                <button
                  key={strategy}
                  type="button"
                  onClick={() => toggleStrategy(strategy)}
                  className={[
                    "h-8 rounded-pill-sm px-4 text-sm leading-5 transition-colors",
                    active
                      ? "bg-primary text-on-primary"
                      : "bg-canvas text-ink shadow-level-1 hover:bg-canvas-soft",
                  ].join(" ")}
                >
                  {strategy}
                </button>
              );
            })}
          </div>
          <p className="text-xs leading-4 text-mute">
            Select one or more strategies to compare in a single run.
          </p>
        </div>

        <Textarea
          label="Description (optional)"
          name="description"
          rows={3}
          value={description}
          onChange={(event) => setDescription(event.target.value)}
          placeholder="What is this run validating?"
        />

        {runError && (
          <p className="rounded-sm bg-error-soft px-3 py-2 text-sm leading-5 text-error-deep">
            {runError}
          </p>
        )}
      </Modal>
    </div>
  );
}
