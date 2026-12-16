"""LLM-as-judge parsing, failure handling, and service integration.

No live model is needed: a fake provider returns the judge's JSON reply.
"""
import pytest

from app.evaluation import service as service_module
from app.evaluation.judge import judge_faithfulness
from app.evaluation.service import EvaluationService, load_dataset
from app.models.schemas import ChunkMetadata, RetrievedChunk


class _ReplyLLM:
    def __init__(self, reply: str):
        self.reply = reply
        self.calls: list[tuple[str, str, float]] = []

    async def complete(self, system: str, user: str, temperature: float = 0.2) -> str:
        self.calls.append((system, user, temperature))
        return self.reply


@pytest.mark.asyncio
async def test_judge_scores_each_claim_at_temperature_zero():
    llm = _ReplyLLM(
        '{"verdicts": [{"claim": 1, "supported": true}, '
        '{"claim": 2, "supported": false}]}'
    )

    score, supported, total = await judge_faithfulness(
        llm, "How many days?", "First claim. Second claim.", "Context text.",
    )

    assert (score, supported, total) == (0.5, 1, 2)
    assert llm.calls[0][2] == 0.0
    assert "First claim." in llm.calls[0][1]
    assert "Second claim." in llm.calls[0][1]
    assert "Context text." in llm.calls[0][1]


@pytest.mark.asyncio
async def test_judge_parses_json_embedded_in_prose():
    llm = _ReplyLLM(
        'Here are the verdicts:\n'
        '{"verdicts": [{"claim": 1, "supported": true}]}\nDone.'
    )

    assert await judge_faithfulness(llm, "q", "One claim.", "c") == (1.0, 1, 1)


@pytest.mark.asyncio
async def test_empty_answer_needs_no_judge_call():
    llm = _ReplyLLM("unused")
    assert await judge_faithfulness(llm, "q", "", "ctx") == (0.0, 0, 0)
    assert llm.calls == []


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "reply",
    [
        "not JSON at all",
        '{"verdicts": "not a list"}',
        '{"verdicts": [{"claim": 1}]}',
        '{"verdicts": [{"claim": 1, "supported": true}]}',   # second claim omitted
        '{"verdicts": [{"claim": "one", "supported": true}]}',
        '{"verdicts": [{"claim": 1, "supported": true}, '
        '{"claim": 2, "supported": true}, {"claim": 3, "supported": true}]}',  # extra claim
        '{"verdicts": [{"claim": 1, "supported": true}, '
        '{"claim": 1, "supported": false}, {"claim": 2, "supported": true}]}',  # duplicate
    ],
)
async def test_malformed_or_partial_judge_reply_raises(reply):
    """A broken reply must not become a silent zero (or a partial score)."""
    llm = _ReplyLLM(reply)
    with pytest.raises(ValueError):
        await judge_faithfulness(llm, "q", "First claim. Second claim.", "ctx")


# ---------------------------------------------------------------------------
# Service integration
# ---------------------------------------------------------------------------

_ENTRY = {
    "id": "q-leave-policy",
    "stratum": "single_fact",
    "question": "How many annual leave days does each employee receive?",
    "answerable": True,
    "expected_document_ids": ["doc"],
    "expected": {
        "gold_quotes": ["Every full-time employee receives 20 annual leave days per calendar year"],
        "required_facts": [{"id": "leave-days", "any_of": ["20 annual leave days"]}],
        "tools": ["enterprise_rag"],
    },
}


class _StubRetrieval:
    async def retrieve(self, question, user, strategy=None, top_k=8):
        chunk = RetrievedChunk(
            text="Every full-time employee receives 20 annual leave days per calendar year.",
            metadata=ChunkMetadata(
                document_id="doc", chunk_id="c1", title="HR Handbook",
                source="hr-handbook.md",
            ),
            score=1.0,
        )
        return type("Result", (), {"chunks": [chunk]})()


class _ServiceLLM:
    def __init__(self, judge_reply: str | None = None, raise_on_judge: bool = False):
        self.judge_reply = judge_reply
        self.raise_on_judge = raise_on_judge
        self.answer_calls = 0
        self.judge_calls = 0

    async def complete(self, system: str, user: str, temperature: float = 0.2) -> str:
        if "evaluation judge" in system.lower():
            self.judge_calls += 1
            if self.raise_on_judge:
                raise RuntimeError("judge down")
            return self.judge_reply or ""
        self.answer_calls += 1
        return "Employees receive 20 annual leave days [Source 1]"


class _FakeDB:
    def __init__(self):
        self.added: list = []

    def add(self, item) -> None:
        self.added.append(item)

    async def commit(self) -> None:
        pass


def _enable_judge(monkeypatch, enabled: bool = True) -> None:
    settings = service_module.get_settings().model_copy(
        update={"eval_judge_enabled": enabled}
    )
    monkeypatch.setattr(service_module, "get_settings", lambda: settings)
    monkeypatch.setattr(service_module, "load_dataset", lambda: [dict(_ENTRY)])


@pytest.mark.asyncio
async def test_enabled_judge_averages_its_score_instead_of_crashing(monkeypatch):
    """Regression: judge returned a tuple and the run crashed in _avg()."""
    _enable_judge(monkeypatch)
    llm = _ServiceLLM(
        judge_reply='{"verdicts": [{"claim": 1, "supported": true}]}'
    )

    run = await EvaluationService(_StubRetrieval(), llm=llm).run(
        _FakeDB(), name="judge-test",
    )

    assert llm.answer_calls == 1
    assert llm.judge_calls == 1
    row = run.details[0]
    assert row["judge_faithfulness"] == 1.0
    assert row["judge_supported"] == 1
    assert row["judge_total"] == 1
    assert row["judge_error"] is None
    assert run.metrics["judge_faithfulness"] == 1.0
    assert run.metrics["claim_faithfulness"] == 1.0   # deterministic score kept


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("judge_reply", "raise_on_judge", "expected_error"),
    [
        (None, True, "RuntimeError: judge down"),
        ("not JSON", False, "ValueError: judge returned no JSON object"),
        ("unused", False, "ValueError"),
    ],
)
async def test_judge_failure_is_recorded_not_averaged_as_zero(
    monkeypatch, judge_reply, raise_on_judge, expected_error,
):
    _enable_judge(monkeypatch)
    llm = _ServiceLLM(judge_reply=judge_reply, raise_on_judge=raise_on_judge)

    run = await EvaluationService(_StubRetrieval(), llm=llm).run(
        _FakeDB(), name="judge-failure-test",
    )

    row = run.details[0]
    assert row["judge_faithfulness"] is None
    assert row["judge_error"] is not None
    assert row["judge_error"].startswith(expected_error)
    assert "judge_faithfulness" not in run.metrics
    # The deterministic answer score is unaffected by judge availability.
    assert row["answer_correctness"] == 1.0
    assert run.metrics["answer_correctness"] == 1.0
