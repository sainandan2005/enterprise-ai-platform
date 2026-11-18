"""Agent trajectory evaluation (2026 practice; complements FR-038..FR-040).

Scores the agent's *decisions*, not just its answers:
  - tool_correctness: did the planner pick the tools the gold label expects?
  - plan_efficiency: FR-028 — did it avoid unnecessary tool calls?
  - routing_accuracy: did classification land on the expected category?

The planner and heuristic classifier are pure functions, so trajectory checks
run without LLM calls or infrastructure — safe for every CI run.

`evaluate_trajectory` is async because classification may call the LLM; use
`asyncio.run(evaluate_trajectory(...))` from sync contexts (tests, gate
script). The heuristic classifier path is deterministic and costs nothing.
"""
from __future__ import annotations

import asyncio
from dataclasses import dataclass, field

from app.agents import OrchestrationAgent
from app.evaluation.metrics import trajectory_scores
from app.models.schemas import UserProfile

EVAL_USER = UserProfile(
    id="eval", email="eval@local", full_name="Evaluator",
    role="Administrator", department="Engineering", country="US",
)

# Gold labels per stratum. `expected_tools` is what a correct minimal plan
# should contain; `expected_category` is the classifier's target category.
STRATUM_EXPECTATIONS = {
    "single_fact": {"expected_tools": ["enterprise_rag"]},
    "multi_hop": {"expected_tools": ["graphrag", "enterprise_rag"]},
    "comparative": {"expected_tools": ["enterprise_rag"]},
    "unanswerable": {"expected_tools": ["enterprise_rag"]},
}


@dataclass
class TrajectoryResult:
    question: str
    classification: str
    planned_tools: list[str]
    expected_tools: list[str]
    tool_correctness: float          # fraction of expected tools present in plan
    unnecessary_tools: int           # FR-028 violation count
    missing_tools: int
    tool_precision: float = 0.0
    tool_f1: float = 0.0
    exact_plan_match: float = 0.0


@dataclass
class TrajectoryReport:
    results: list[TrajectoryResult] = field(default_factory=list)
    tool_correctness_avg: float = 0.0
    tool_precision_avg: float = 0.0
    tool_f1_avg: float = 0.0
    exact_plan_match_rate: float = 0.0
    avg_tools_per_query: float = 0.0
    fr028_violation_rate: float = 0.0   # share of queries with any unnecessary tool

    def to_dict(self) -> dict:
        return {
            "tool_correctness": self.tool_correctness_avg,
            "tool_precision": self.tool_precision_avg,
            "tool_f1": self.tool_f1_avg,
            "exact_plan_match": self.exact_plan_match_rate,
            "avg_tools_per_query": self.avg_tools_per_query,
            "fr028_unnecessary_tool_rate": self.fr028_violation_rate,
        }


async def evaluate_trajectory(
    agent: OrchestrationAgent,
    dataset: list[dict],
    user: UserProfile = EVAL_USER,
) -> TrajectoryReport:
    """Run classify→plan only (no tool execution) and score the plans.

    Async so it composes inside an existing event loop (gate script, tests).
    """
    report = TrajectoryReport()
    counters = {
        "correct": [], "precision": [], "f1": [], "exact": [],
        "tools": 0, "violations": 0,
    }

    async def _run() -> None:
        for entry in dataset:
            question = entry["question"]
            stratum = entry.get("stratum", "single_fact")
            expectations = STRATUM_EXPECTATIONS.get(stratum, {})

            state = await agent._classify({"question": question, "user": user})
            classification = state["classification"]
            planned = list(agent._plan(state)["plan"])

            # Per-question gold labels win over the stratum default. Stratum
            # defaults mislabelled mixed questions, which deflated the score.
            expected = (
                list((entry.get("expected") or {}).get("tools", []))
                or list(entry.get("expected_tools", []))
                or list(expectations.get("expected_tools", []))
            )
            scores = trajectory_scores(planned, expected)

            if scores["unnecessary_tools"] > 0:
                counters["violations"] += 1
            counters["correct"].append(scores["tool_recall"])
            counters["precision"].append(scores["tool_precision"])
            counters["f1"].append(scores["tool_f1"])
            counters["exact"].append(scores["exact_match"])
            counters["tools"] += len(planned)

            report.results.append(TrajectoryResult(
                question=question,
                classification=classification,
                planned_tools=planned,
                expected_tools=sorted(set(expected)),
                tool_correctness=scores["tool_recall"],
                unnecessary_tools=scores["unnecessary_tools"],
                missing_tools=scores["missing_tools"],
                tool_precision=scores["tool_precision"],
                tool_f1=scores["tool_f1"],
                exact_plan_match=scores["exact_match"],
            ))

    await _run()

    n = max(1, len(report.results))
    report.tool_correctness_avg = round(sum(counters["correct"]) / n, 4)
    report.tool_precision_avg = round(sum(counters["precision"]) / n, 4)
    report.tool_f1_avg = round(sum(counters["f1"]) / n, 4)
    report.exact_plan_match_rate = round(sum(counters["exact"]) / n, 4)
    report.avg_tools_per_query = round(counters["tools"] / n, 3)
    report.fr028_violation_rate = round(counters["violations"] / n, 4)
    return report
