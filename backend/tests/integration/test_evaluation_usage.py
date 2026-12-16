"""A run's cost must cover every call it makes, not only its answers.

``token_cost`` meters answer generation. The trajectory phase classifies each
question with a second call, so a run planned from ``token_cost`` is under-budgeted
for any provider. This test runs the service against a stubbed retriever and a
mocked HTTP transport, so the accounting is exercised without network or tokens.
"""
import httpx
import pytest

from app.evaluation.service import EvaluationService, load_dataset
from app.models.schemas import ChunkMetadata, RetrievedChunk
from app.tools.llm import OpenAICompatibleLLM, usage_meter

QUOTE = "Every full-time employee receives 20 annual leave days per calendar year."


class _StubRetrieval:
    """Returns one citable chunk for every question, so each one calls the LLM."""

    async def retrieve(self, question, user, strategy=None, top_k=8):
        chunk = RetrievedChunk(
            text=QUOTE,
            metadata=ChunkMetadata(
                document_id="d1", chunk_id="c1", title="Leave Policy",
                source="handbook.md",
            ),
            score=0.9,
        )
        return type("Result", (), {"chunks": [chunk]})()


def _mocked_llm(calls: list) -> OpenAICompatibleLLM:
    body = {
        "choices": [{"message": {"content": "Three environments [Source 1]"}}],
        "usage": {"prompt_tokens": 100, "completion_tokens": 20},
    }

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return httpx.Response(200, json=body)

    return OpenAICompatibleLLM(
        api_key="test", model="test", base_url="https://llm.example.test/v1",
        client=httpx.AsyncClient(transport=httpx.MockTransport(handler)),
    )


@pytest.mark.asyncio
async def test_run_reports_total_usage_and_call_count(db_session):
    usage_meter.reset()
    calls: list = []
    service = EvaluationService(_StubRetrieval(), llm=_mocked_llm(calls))

    run = await service.run(db_session, name="usage-test")

    questions = len(load_dataset())
    assert len(calls) == questions
    # token_cost keeps its old meaning: answer generation only.
    assert run.metrics["token_cost"] == questions * 120
    # The run total is what a repeat count should be planned from.
    assert run.metrics["llm_calls"] == questions
    assert run.metrics["token_cost_run_total"] == questions * 120
    assert run.metrics["token_cost_run_total_per_question"] == pytest.approx(120.0)


@pytest.mark.asyncio
async def test_usage_totals_are_absent_when_no_llm_is_used(db_session):
    usage_meter.reset()
    run = await EvaluationService(_StubRetrieval(), llm=None).run(db_session, name="no-llm")

    assert "token_cost" not in run.metrics
    assert "token_cost_run_total" not in run.metrics
    assert "llm_calls" not in run.metrics
