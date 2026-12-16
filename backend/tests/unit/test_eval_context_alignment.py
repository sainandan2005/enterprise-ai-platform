"""Answer and citation metrics must use the sources the model actually saw.

ContextEngineer drops near-duplicate chunks and trims to the token budget, then
renumbers the survivors ``[Source 1..N]``. Raw retrieval order is therefore not
the prompt's source list; these tests pin the aligned behaviour.
"""
import pytest

from app.evaluation import service as service_module
from app.evaluation.service import EvaluationService, load_dataset
from app.models.schemas import ChunkMetadata, RetrievedChunk
from app.rag.context_engineering import ContextEngineer


def _chunk(chunk_id: str, text: str, document_id: str = "doc") -> RetrievedChunk:
    return RetrievedChunk(
        text=text,
        metadata=ChunkMetadata(
            document_id=document_id, chunk_id=chunk_id, title="HR Handbook",
            source="hr-handbook.md",
        ),
        score=1.0,
    )


# c2 is a near-duplicate of c1 (100% of c1's words), so ContextEngineer keeps
# c1 and drops c2. c2 nevertheless carries the "25 days" fact that raw
# retrieval order would put at [Source 2] / include in raw context text.
CHUNKS = [
    _chunk("c1", "Every full-time employee receives 20 annual leave days per calendar year."),
    _chunk(
        "c2",
        "Every full-time employee receives 20 annual leave days per calendar year. "
        "Employees with the title Manager or above receive 25 days.",
    ),
    _chunk("c3", "The capital of France is Paris."),
]


class _StubRetrieval:
    async def retrieve(self, question, user, strategy=None, top_k=8):
        return type("Result", (), {"chunks": list(CHUNKS)})()


class _AnswerLLM:
    async def complete(self, system, user, temperature=0.2):
        if "manager" in user.lower():
            return "Managers receive 25 days [Source 1]."
        return "Every full-time employee receives 20 annual leave days per calendar year [Source 2]."


class _FakeDB:
    def __init__(self):
        self.added: list = []

    def add(self, item) -> None:
        self.added.append(item)

    async def commit(self) -> None:
        pass


def _small_dataset():
    by_id = {entry["id"]: entry for entry in load_dataset()}
    return [by_id["q-leave-policy"], by_id["q-leave-manager"]]


def test_context_engineer_exposes_selected_sources_in_source_order():
    block = ContextEngineer().build(list(CHUNKS))

    # c2 is dropped, so the prompt's [Source 2] is c3, not raw retrieval's c2.
    assert [chunk_id for chunk_id, _ in block["sources"]] == ["c1", "c3"]
    assert block["chunks_used"] == 2
    assert block["sources"][0][1].startswith("Every full-time employee")
    assert block["sources"][1][1] == "The capital of France is Paris."


@pytest.mark.asyncio
async def test_citations_and_grounding_use_selected_sources_not_raw_retrieval(monkeypatch):
    settings = service_module.get_settings().model_copy(
        update={"eval_judge_enabled": False}
    )
    monkeypatch.setattr(service_module, "get_settings", lambda: settings)
    monkeypatch.setattr(service_module, "load_dataset", _small_dataset)

    run = await EvaluationService(_StubRetrieval(), llm=_AnswerLLM()).run(
        _FakeDB(), name="alignment-test",
    )
    details = {row["id"]: row for row in run.details}

    policy = details["q-leave-policy"]
    assert policy["retrieved_chunks"] == ["c1", "c2", "c3"]   # raw retrieval kept
    assert policy["context_chunks"] == ["c1", "c3"]           # what the model saw
    assert policy["answer_correctness"] == 1.0
    # [Source 2] is c3 ("Paris"), which does not support the asserted leave fact.
    # Before alignment this cited raw c2 and scored 1.0 on both.
    assert policy["citations_valid"] == 1
    assert policy["groundedness"] == 1.0
    assert policy["citation_coverage"] == 0.0
    assert policy["citation_precision"] == 0.0
    assert policy["citation_recall"] == 0.0

    manager = details["q-leave-manager"]
    assert manager["facts_covered"] == ["manager-days"]
    assert manager["answer_correctness"] == 1.0
    # "25 days" exists only in dropped c2. The selected context has no support,
    # so the claim is unsupported and the asserted fact is unbacked.
    assert manager["claim_faithfulness"] == 0.0
    assert manager["potential_hallucination"] is True
    assert manager["citation_coverage"] == 0.0

    assert run.metrics["per_stratum"]["single_fact"]["n"] == 2
    assert run.metrics["answerable_questions"] == 2
