"""Retrieval strategies: pluggable, single-responsibility retrieval algorithms
(SAD §23, FR-013/FR-014). Each strategy owns exactly one way of turning a query
into ranked candidate chunks. They never call an LLM and never rerank.
"""
import math
from abc import ABC, abstractmethod
from collections import Counter

from app.models.schemas import RetrievedChunk, UserProfile
from app.rag.vector_store import reciprocal_rank_fusion
from app.utils.tokenization import tokenize


# ---------------------------------------------------------------------------
# BM25 (pure-Python; no new dependencies, technology-decisions unchanged)
# ---------------------------------------------------------------------------


class BM25Scorer:
    """Pure BM25 over chunk payloads fetched by filter. Used only for keyword
    retrieval — semantic ranking stays in Qdrant."""

    def __init__(self, k1: float = 1.5, b: float = 0.75):
        self.k1 = k1
        self.b = b

    def score(self, query_terms: list[str], docs: list[tuple[RetrievedChunk, list[str]]]) -> list[RetrievedChunk]:
        if not query_terms or not docs:
            return []
        n_docs = len(docs)
        df: Counter[str] = Counter()
        for _, tokens in docs:
            df.update(set(tokens))
        avg_len = sum(len(t) for _, t in docs) / n_docs or 1.0
        n_q = len(query_terms)

        scored: list[tuple[RetrievedChunk, float]] = []
        for chunk, tokens in docs:
            tf = Counter(tokens)
            doc_len = len(tokens)
            s = 0.0
            for term in query_terms:
                if term not in df:
                    continue
                idf = math.log(1 + (n_docs - df[term] + 0.5) / (df[term] + 0.5))
                numerator = tf.get(term, 0) * (self.k1 + 1)
                denominator = tf.get(term, 0) + self.k1 * (1 - self.b + self.b * doc_len / avg_len)
                s += idf * (numerator / denominator if denominator else 0.0)
            # normalize by √n to keep scales comparable with cosine similarities
            scored.append((chunk, s / (n_q ** 0.5 or 1.0)))
        scored.sort(key=lambda x: x[1], reverse=True)
        ranked = []
        for chunk, s in scored:
            ranked.append(chunk.model_copy(update={"score": round(s, 6), "retrieval_source": "keyword"}))
        return ranked


# ---------------------------------------------------------------------------
# Strategy interface (DIP: pipeline depends on this, not VectorStore directly)
# ---------------------------------------------------------------------------


class RetrievalStrategy(ABC):
    """What turns a user query into ranked candidate chunks."""

    name: str = "base"

    @abstractmethod
    async def retrieve(
        self,
        query: str,
        query_vector: list[float],
        user: UserProfile,
        top_n: int,
        filters: dict | None = None,
    ) -> list[RetrievedChunk]:
        ...


class VectorSearchStrategy(RetrievalStrategy):
    """Pure semantic search over Qdrant."""

    name = "vector"

    def __init__(self, vector_store):
        self._store = vector_store

    async def retrieve(self, query, query_vector, user, top_n, filters=None):
        return await self._store.semantic_search(query_vector, user, top_n, filters)


class HybridSearchStrategy(RetrievalStrategy):
    """Semantic + BM25 keyword search, combined with Reciprocal Rank Fusion.

    Configurable via weights (semantic_weight / keyword_weight); defaults from
    settings. RRF removes the need to calibrate score distributions.
    """

    name = "hybrid"

    def __init__(self, vector_store, semantic_weight: float = 0.7, keyword_weight: float = 0.3,
                 bm25_k1: float = 1.5, bm25_b: float = 0.75):
        self._store = vector_store
        self.semantic_weight = semantic_weight
        self.keyword_weight = keyword_weight
        self._bm25 = BM25Scorer(k1=bm25_k1, b=bm25_b)

    async def retrieve(self, query, query_vector, user, top_n, filters=None):
        semantic = await self._store.semantic_search(query_vector, user, top_n, filters)

        # fetch raw keyword docs (payload keywords) for BM25 ranking
        terms = tokenize(query)
        keyword_docs = []
        if terms:
            keyword_docs = await self._store.fetch_keyword_documents(terms, user, top_n, filters)
        keyword_ranked = self._bm25.score(terms, keyword_docs)

        return reciprocal_rank_fusion(
            [semantic, keyword_ranked],
            weights=[self.semantic_weight, self.keyword_weight],
        )[:top_n]


class RetrievalStrategyFactory:
    """Configuration-driven strategy selection (FR-013, FR-014; config over code)."""

    def __init__(self, settings, vector_store):
        self._settings = settings
        self._store = vector_store
        self._registry: dict[str, RetrievalStrategy] = {
            "vector": VectorSearchStrategy(vector_store),
            "hybrid": HybridSearchStrategy(
                vector_store,
                semantic_weight=settings.hybrid_semantic_weight,
                keyword_weight=settings.hybrid_keyword_weight,
            ),
        }

    def register(self, strategy: RetrievalStrategy) -> None:
        self._registry[strategy.name] = strategy

    def get(self, name: str) -> RetrievalStrategy:
        try:
            return self._registry[name]
        except KeyError as exc:
            from app.utils.errors import ValidationError
            raise ValidationError(f"Unknown retrieval strategy: {name}") from exc

    @property
    def default(self) -> RetrievalStrategy:
        return self.get(self._settings.retrieval_strategy)
