"""Unit tests for the retrieval layer (FR-013..FR-016, milestone 9).

These target the strategy interface and pure functions — no network or Qdrant.
"""
import pytest

from app.models.schemas import ChunkMetadata, RetrievedChunk, UserProfile
from app.retrieval.strategies import (
    BM25Scorer,
    HybridSearchStrategy,
    RetrievalStrategyFactory,
    VectorSearchStrategy,
    reciprocal_rank_fusion,
    tokenize,
)
from app.utils.errors import ValidationError

ADMIN = UserProfile(id="1", email="a@x", full_name="A", role="Administrator",
                    department="Engineering", country="US")


def _chunk(chunk_id: str, text: str = "", score: float = 0.0) -> RetrievedChunk:
    return RetrievedChunk(
        text=text or f"text of {chunk_id}",
        metadata=ChunkMetadata(document_id="doc", chunk_id=chunk_id, title="t", source="s"),
        score=score,
    )


class FakeStore:
    """Minimal stand-in for VectorStore with known data."""

    def __init__(self):
        self.semantic_hits = []
        self.keyword_payloads = []

    async def semantic_search(self, vec, user, top_n, filters=None):
        return [c.model_copy(update={"retrieval_source": "vector"}) for c in self.semantic_hits[:top_n]]

    async def fetch_keyword_documents(self, terms, user, limit=200, filters=None):
        return self.keyword_payloads


class TestBM25:
    def test_scores_relevant_chunk_higher(self):
        scorer = BM25Scorer()
        docs = [
            (_chunk("c1", "leave policy allows twenty vacation days"), tokenize("leave policy allows twenty vacation days")),
            (_chunk("c2", "expense reports require receipts"), tokenize("expense reports require receipts")),
        ]
        ranked = scorer.score(tokenize("vacation leave"), docs)
        assert ranked[0].metadata.chunk_id == "c1"

    def test_empty_query_returns_empty(self):
        assert BM25Scorer().score([], []) == []


class TestRRF:
    def test_weighted_fusion(self):
        semantic = [_chunk("a"), _chunk("b")]
        keyword = [_chunk("x"), _chunk("a")]
        fused = reciprocal_rank_fusion([semantic, keyword], weights=[0.7, 0.3])
        ids = [c.metadata.chunk_id for c in fused]
        assert ids[0] == "a"  # appears in both lists, wins fusion

    def test_weights_applied(self):
        semantic = [_chunk("s1")]
        keyword = [_chunk("k1")]
        strong_semantic = reciprocal_rank_fusion([semantic, keyword], weights=[1.0, 0.01])
        assert strong_semantic[0].metadata.chunk_id == "s1"
        strong_keyword = reciprocal_rank_fusion([semantic, keyword], weights=[0.01, 1.0])
        assert strong_keyword[0].metadata.chunk_id == "k1"


class TestStrategyInterface:
    @pytest.mark.asyncio
    async def test_vector_strategy_calls_semantic(self):
        store = FakeStore()
        store.semantic_hits = [_chunk("v1")]
        strategy = VectorSearchStrategy(store)
        out = await strategy.retrieve("q", [0.1, 0.2], ADMIN, top_n=5)
        assert out[0].metadata.chunk_id == "v1"
        assert out[0].retrieval_source == "vector"

    @pytest.mark.asyncio
    async def test_hybrid_strategy_combines(self):
        store = FakeStore()
        store.semantic_hits = [_chunk("a")]
        store.keyword_payloads = [
            (_chunk("b",), ["query", "relevant"]),
            (_chunk("a"), ["query"]),
        ]
        strategy = HybridSearchStrategy(store, semantic_weight=0.7, keyword_weight=0.3)
        out = await strategy.retrieve("query", [0.1], ADMIN, top_n=5)
        ids = [c.metadata.chunk_id for c in out]
        assert set(ids) == {"a", "b"}

    def test_factory_returns_expected(self):
        from app.config import get_settings

        factory = RetrievalStrategyFactory(get_settings(), FakeStore())
        assert isinstance(factory.get("vector"), VectorSearchStrategy)
        assert isinstance(factory.get("hybrid"), HybridSearchStrategy)
        assert factory.default is factory.get("hybrid")

    def test_factory_rejects_unknown(self):
        from app.config import get_settings

        factory = RetrievalStrategyFactory(get_settings(), FakeStore())
        with pytest.raises(ValidationError):
            factory.get("does-not-exist")

    def test_factory_extensible(self):
        from app.config import get_settings

        factory = RetrievalStrategyFactory(get_settings(), FakeStore())

        class Custom(HybridSearchStrategy):
            name = "custom"

        factory.register(Custom(FakeStore()))
        assert isinstance(factory.get("custom"), HybridSearchStrategy)


class TestTokenize:
    def test_lowercase_and_clean(self):
        assert tokenize("Hello, WORLD! foo_bar") == ["hello", "world", "foo", "bar"]

    def test_empty(self):
        assert tokenize("") == []
