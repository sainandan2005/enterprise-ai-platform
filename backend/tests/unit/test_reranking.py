"""Unit tests for the Reranker interface contract (FR-017)."""
import pytest

from app.models.schemas import ChunkMetadata, RetrievedChunk
from app.reranking import NoOpReranker, Reranker, RerankerFactory


def _chunk(chunk_id: str, score: float) -> RetrievedChunk:
    return RetrievedChunk(
        text=f"text {chunk_id}",
        metadata=ChunkMetadata(document_id="d", chunk_id=chunk_id, title="t", source="s"),
        score=score,
    )


class ScriptReranker(Reranker):
    async def rerank(self, query, candidates, top_k):
        return list(reversed(candidates))[:top_k]


class TestRerankerInterface:
    @pytest.mark.asyncio
    async def test_noop_preserves_order_and_truncates(self):
        candidates = [_chunk("a", 0.9), _chunk("b", 0.8), _chunk("c", 0.7)]
        out = await NoOpReranker().rerank("q", candidates, top_k=2)
        assert [c.metadata.chunk_id for c in out] == ["a", "b"]

    @pytest.mark.asyncio
    async def test_custom_reranker_reorders(self):
        candidates = [_chunk("a", 0.9), _chunk("b", 0.8), _chunk("c", 0.7)]
        out = await ScriptReranker().rerank("q", candidates, top_k=2)
        assert [c.metadata.chunk_id for c in out] == ["c", "b"]

    @pytest.mark.asyncio
    async def test_empty_input_ok(self):
        assert await ScriptReranker().rerank("q", [], top_k=5) == []

    def test_factory_returns_reranker(self):
        from app.reranking import HttpCrossEncoderReranker
        assert isinstance(RerankerFactory.create(), HttpCrossEncoderReranker)
