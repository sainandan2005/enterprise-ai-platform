"""Unit tests for context engineering (FR-018) and evaluation metrics."""
from app.models.schemas import ChunkMetadata, RetrievedChunk
from app.rag.context_engineering import ContextEngineer
from app.evaluation.service import _ndcg, _precision_at_k, _recall_at_k, _reciprocal_rank


def _chunk(chunk_id: str, text: str, doc="doc") -> RetrievedChunk:
    return RetrievedChunk(
        text=text,
        metadata=ChunkMetadata(document_id=doc, chunk_id=chunk_id, title="T",
                               source="s.md", section="S", page=1),
        score=1.0,
    )


class TestContextEngineer:
    def test_deduplicates_near_identical_chunks(self):
        engineer = ContextEngineer(max_context_tokens=4000, max_chunks=8)
        chunks = [
            _chunk("c1", "annual leave is twenty days for all employees"),
            _chunk("c2", "annual leave is twenty days for all employees"),
            _chunk("c3", "vpn access requires filing a ticket with IT"),
        ]
        result = engineer.build(chunks)
        assert result["chunks_used"] == 2

    def test_respects_max_chunks(self):
        engineer = ContextEngineer(max_context_tokens=4000, max_chunks=2)
        chunks = [_chunk(f"c{i}", f"completely distinct text about topic number {i} {i * 37}")
                  for i in range(6)]
        result = engineer.build(chunks)
        assert result["chunks_used"] <= 2

    def test_citations_preserved_with_metadata(self):
        engineer = ContextEngineer()
        result = engineer.build([_chunk("c1", "remote work policy allows two days weekly")])
        citation = result["citations"][0]
        assert citation.title == "T"
        assert citation.page == 1
        assert "[Source 1]" in result["context"]


class TestEvaluationMetrics:
    def test_precision_recall(self):
        retrieved = ["d1", "d2", "d3"]
        relevant = {"d1", "d3"}
        assert _precision_at_k(retrieved, relevant, 3) == 2 / 3
        assert _recall_at_k(retrieved, relevant, 3) == 1.0

    def test_mrr(self):
        assert _reciprocal_rank(["x", "d1"], {"d1"}) == 0.5
        assert _reciprocal_rank(["x"], {"d1"}) == 0.0

    def test_ndcg_bounds(self):
        relevant = {"d1", "d2"}
        assert _ndcg(["d1", "d2"], relevant, 2) == 1.0
        assert _ndcg(["x", "y"], relevant, 2) == 0.0
