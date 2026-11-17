"""Unit tests for the trajectory evaluator (agent decision scoring)."""
import pytest

from app.agents import OrchestrationAgent
from app.evaluation.service import load_dataset
from app.evaluation.trajectory import evaluate_trajectory


class _NoOpLLM:
    async def complete(self, system, user, temperature=0.2):
        return ""

    async def stream(self, system, user, temperature=0.2):
        yield ""


@pytest.fixture
def agent():
    return OrchestrationAgent(_NoOpLLM(), None, None, None)


def test_golden_dataset_has_required_fields():
    dataset = load_dataset()
    assert len(dataset) >= 40, "gold set should have grown to a meaningful size"
    for entry in dataset:
        assert entry["id"]
        assert entry["question"]
        assert "stratum" in entry
        assert isinstance(entry["expected_document_ids"], list)
        expected = entry["expected"]
        assert isinstance(expected["gold_quotes"], list)
        assert isinstance(expected["required_facts"], list)
        assert expected["tools"], f"{entry['id']} needs a per-question tool label"
        if entry["answerable"]:
            assert expected["gold_quotes"], f"{entry['id']} needs a gold quote"
            assert expected["required_facts"], f"{entry['id']} needs required facts"
        else:
            assert expected["gold_quotes"] == []
            assert entry["expected_document_ids"] == []


def test_golden_dataset_strata_coverage():
    dataset = load_dataset()
    strata = {e.get("stratum") for e in dataset}
    assert {"single_fact", "multi_hop", "comparative", "unanswerable"} <= strata


def test_unanswerable_queries_expect_refusal():
    dataset = load_dataset()
    unanswerable = [e for e in dataset if e["stratum"] == "unanswerable"]
    assert unanswerable, "unanswerable stratum must exist"
    for e in unanswerable:
        assert e.get("expect_refusal") is True
        assert e["answerable"] is False
        assert e["expected_document_ids"] == []


def test_planner_routes_single_fact_to_rag(agent):
    planned = agent._plan({"classification": "enterprise_documents", "question": "x"})["plan"]
    assert planned == ["enterprise_rag"]


def test_planner_routes_multi_hop_with_graphrag(agent):
    planned = agent._plan({"classification": "relationship_query", "question": "x"})["plan"]
    assert "graphrag" in planned


def test_planner_general_conversation_uses_no_tools(agent):
    planned = agent._plan({"classification": "general_conversation", "question": "hi"})["plan"]
    assert planned == []


def test_planner_minimality_fr028(agent):
    """FR-028: no classification may plan tools outside its allowed set."""
    plan_map = {
        "enterprise_documents": ["enterprise_rag"],
        "structured_data": ["sql"],
        "relationship_query": ["graphrag", "enterprise_rag"],
        "calculation": ["calculator"],
        "multi_source": ["sql", "enterprise_rag"],
        "general_conversation": [],
    }
    for classification, allowed in plan_map.items():
        planned = agent._plan({"classification": classification, "question": "q"})["plan"]
        assert set(planned) <= set(allowed), f"{classification} over-planned: {planned}"


def test_trajectory_report_scores_plans(agent):
    """evaluate_trajectory scores plans without executing tools or calling infra.

    With a no-op LLM, the heuristic classifier routes the leave question to
    structured_data (plan=[sql]) and the relationship question to graphrag.
    Expectations come from STRATUM_EXPECTATIONS, so both plans are scored
    against realistic gold labels rather than tautologies.
    """
    dataset = [
        {"question": "How many annual leave days do employees get?",
         "stratum": "single_fact"},
        {"question": "Who works on the RAG Platform?",
         "stratum": "multi_hop"},
    ]
    import asyncio
    report = asyncio.run(evaluate_trajectory(agent, dataset))
    d = report.to_dict()
    assert len(report.results) == 2
    assert 0.0 <= d["tool_correctness"] <= 1.0
    assert 0.0 <= d["fr028_unnecessary_tool_rate"] <= 1.0
    # The multi_hop question must route through graphrag (its defining trait).
    multi = report.results[1]
    assert "graphrag" in multi.planned_tools
    # The single-fact leave question mentions numbers -> structured_data per
    # heuristic keywords; plan should be exactly ['sql'].
    single = report.results[0]
    assert single.planned_tools == ["sql"]
