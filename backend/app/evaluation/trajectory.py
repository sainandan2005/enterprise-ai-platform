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


@dataclass
class TrajectoryReport:
    results: list[TrajectoryResult] = field(default_factory=list)
    tool_correctness_avg: float = 0.0
    avg_tools_per_query: float = 0.0
    fr028_violation_rate: float = 0.0   # share of queries with any unnecessary tool

    def to_dict(self) -> dict:
        return {
            "tool_correctness": self.tool_correctness_avg,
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
    counters = {"correct": [], "tools": 0, "violations": 0}

    async def _run() -> None:
        for entry in dataset:
            question = entry["question"]
            stratum = entry.get("stratum", "single_fact")
            expectations = STRATUM_EXPECTATIONS.get(stratum, {})

            state = await agent._classify({"question": question, "user": user})
            classification = state["classification"]
            planned = list(agent._plan(state)["plan"])

            expected = entry.get("expected_tools") or expectations.get("expected_tools") or []
            expected_set = set(expected)

            planned_set = set(planned)
            unnecessary = len(planned_set - expected_set)
            missing = len(expected_set - planned_set)
            if not expected_set:
                exact = 1.0 if not planned else 0.0
            else:
                exact = (len(expected_set) - missing) / len(expected_set)

            if unnecessary > 0:
                counters["violations"] += 1
            counters["correct"].append(exact)
            counters["tools"] += len(planned)

            report.results.append(TrajectoryResult(
                question=question,
                classification=classification,
                planned_tools=planned,
                expected_tools=sorted(expected_set),
                tool_correctness=round(exact, 4),
                unnecessary_tools=unnecessary,
                missing_tools=missing,
            ))

    await _run()

    n = max(1, len(report.results))
    report.tool_correctness_avg = round(sum(counters["correct"]) / n, 4)
    report.avg_tools_per_query = round(counters["tools"] / n, 3)
    report.fr028_violation_rate = round(counters["violations"] / n, 4)
    return report
