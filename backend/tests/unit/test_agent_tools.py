"""Tests for the agent layer's planner bits we can drive without LangGraph state internals.

Routing-and-retry behavior end-to-end is covered by the e2e suite
(test_workflows.py); these stay focused on pure planner logic (SAD §13).
"""
import pytest

from app.agents import OrchestrationAgent
from app.tools.filesystem import FilesystemTool


class _NoOpLLM:
    async def complete(self, *a, **k):
        raise NotImplementedError

    async def stream(self, *a, **k):
        yield ""


class _ClassifyLLM:
    async def complete(self, *a, **k):
        return "general_conversation"


@pytest.mark.asyncio
async def test_resume_question_cannot_be_routed_as_small_talk():
    agent = OrchestrationAgent(_ClassifyLLM(), None, None, None)
    assert await agent._classify_query(
        "Where did Sainandan Mannepalli complete his internship at?"
    ) == "enterprise_documents"


@pytest.mark.asyncio
async def test_plain_greeting_still_routes_to_small_talk():
    agent = OrchestrationAgent(_ClassifyLLM(), None, None, None)
    assert await agent._classify_query("Hello!") == "general_conversation"


@pytest.mark.asyncio
async def test_other_substantive_questions_cannot_be_routed_as_small_talk():
    agent = OrchestrationAgent(_ClassifyLLM(), None, None, None)
    assert await agent._classify_query(
        "What did he work on at his previous company?"
    ) == "enterprise_documents"


def test_heuristic_does_not_treat_substring_hi_as_greeting():
    assert OrchestrationAgent._heuristic_classify(
        "Which historical summaries are available?"
    ) == "enterprise_documents"



@pytest.mark.asyncio
async def test_plan_routes_enterprise_documents_to_rag(admin_user):
    agent = OrchestrationAgent(_NoOpLLM(), None, None, None)
    planned = agent._plan({"classification": "enterprise_documents", "question": "What is the leave policy?"})
    assert planned["plan"] == ["enterprise_rag"]


@pytest.mark.asyncio
async def test_plan_routes_structured_data_to_sql(admin_user):
    agent = OrchestrationAgent(_NoOpLLM(), None, None, None)
    planned = agent._plan({"classification": "structured_data", "question": "What was Q2 revenue?"})
    assert planned["plan"] == ["sql"]


@pytest.mark.asyncio
async def test_plan_routes_relationship_question_to_graphrag(admin_user):
    agent = OrchestrationAgent(_NoOpLLM(), None, None, None)
    planned = agent._plan({"classification": "relationship_query", "question": "Who manages the RAG Platform?"})
    assert planned["plan"] == ["graphrag", "enterprise_rag"]


@pytest.mark.asyncio
async def test_plan_adds_filesystem_when_upload_referenced(admin_user, tmp_path):
    upload = tmp_path / "uploads"
    upload.mkdir(exist_ok=True)
    fs = FilesystemTool(root=str(upload))
    agent = OrchestrationAgent(_NoOpLLM(), None, None, None, filesystem_tool=fs)
    planned = agent._plan({
        "classification": "enterprise_documents",
        "question": "Summarize the uploaded onboarding file",
    })
    assert "filesystem" in planned["plan"]
