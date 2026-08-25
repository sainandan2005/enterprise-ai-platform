"""Retrieval pipeline (FR-013..FR-017; SAD sections 22-27).

Orchestrates: query enhancement → metadata filters → retrieval strategy →
merge/dedupe → similarity threshold → rerank → result. The pipeline never calls
an LLM for generation; it returns ranked candidate chunks only.
"""
import time
import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.embeddings import EmbeddingProvider
from app.models.orm import RetrievalTrace
from app.models.schemas import SearchResult, UserProfile
from app.observability import get_logger
from app.observability.metrics import retrieval_candidates, retrieval_latency
from app.observability.tracing import span
from app.reranking import Reranker
from app.retrieval.strategies import RetrievalStrategyFactory

logger = get_logger()


class RetrievalPipeline:
    """Strategy-agnostic orchestrator. Dependencies are injected (DIP)."""

    def __init__(
        self,
        embeddings: EmbeddingProvider,
        strategy_factory: RetrievalStrategyFactory,
        query_enhancer=None,
        reranker: Reranker | None = None,
        vector_store=None,
    ):
        self._embeddings = embeddings
        self._strategies = strategy_factory
        self._enhancer = query_enhancer
        self._reranker = reranker
        self._vector_store = vector_store
        self._settings = get_settings()

    async def retrieve(
        self,
        query: str,
        user: UserProfile,
        *,
        strategy: str | None = None,
        top_n: int | None = None,
        top_k: int | None = None,
        filters: dict | None = None,
        classification: str | None = None,
        db: AsyncSession | None = None,
    ) -> SearchResult:
        """Retrieval only (no LLM, no reranking, no query enhancement)."""
        started = time.perf_counter()
        request_id = str(uuid.uuid4())
        strategy_name = strategy or self._settings.retrieval_strategy
        top_n = top_n or self._settings.retrieval_top_n
        top_k = top_k or self._settings.retrieval_top_k
        filters = filters or {}

        # 1) Optional enhancement: rewrite → expand → multi-query → HyDE.
        # All stages are toggleable via config and degrade to the original query.
        enhancement: dict | None = None
        if self._enhancer is not None:
            enhancement = await self._enhancer.enhance(query)
            queries = enhancement["queries"]
        else:
            queries = [query]

        # 2) Retrieval (per query variant) + merge + dedupe.
        strategy_impl = self._strategies.get(strategy_name)
        all_candidates = []
        seen_ids: set[str] = set()
        with span("retrieval.queries", strategy=strategy_name, variants=len(queries)):
            for variant in queries:
                query_vector = await self._embeddings.embed(variant)
                hits = await strategy_impl.retrieve(variant, query_vector, user, top_n, filters)
                for hit in hits:
                    if hit.metadata.chunk_id not in seen_ids:
                        seen_ids.add(hit.metadata.chunk_id)
                        all_candidates.append(hit)
        all_candidates.sort(key=lambda c: c.score, reverse=True)

        # 3) Optional similarity threshold.
        threshold = self._settings.similarity_threshold
        if threshold > 0.0:
            all_candidates = [c for c in all_candidates if c.score >= threshold]

        # 4) Reranking (FR-017) — re-scores the top pool for precision before
        # returning top_k to the caller. Toggleable via configuration.
        reranked_with = None
        if self._reranker is not None and self._settings.reranker_enabled:
            pool = all_candidates[: max(top_n, top_k * 3)]
            with span("retrieval.rerank", candidates=len(pool)):
                pool = await self._reranker.rerank(query, pool, top_n)
            reranked_with = getattr(self._reranker, "__class__", type(self._reranker)).__name__
            all_candidates = pool + [c for c in all_candidates if c.metadata.chunk_id not in {p.metadata.chunk_id for p in pool}]

        final = all_candidates[:top_k]
        retrieval_candidates.observe(len(all_candidates))
        elapsed_ms = int((time.perf_counter() - started) * 1000)
        retrieval_latency.observe(elapsed_ms / 1000)

        parent_ids = sorted({c.metadata.parent_id for c in final if c.metadata.parent_id})
        trace = {
            "request_id": request_id,
            "strategy": strategy_name,
            "embedding_model": self._settings.embedding_model_name,
            "query": query,
            "classification": classification,
            "filters": filters,
            "threshold": threshold,
            "latency_ms": elapsed_ms,
            "reranker": reranked_with,
            "reranker_model": self._settings.reranker_model_name if reranked_with else None,
            "enhancement": (
                {
                    "original": enhancement["original"],
                    "rewritten": enhancement.get("rewritten"),
                    "expanded": enhancement.get("expanded"),
                    "multi_queries": enhancement.get("multi_queries"),
                    "hyde": enhancement.get("hyde"),
                    "techniques": enhancement["techniques"],
                    "queries_executed": enhancement["queries"],
                }
                if enhancement and enhancement["techniques"]
                else None
            ),
            "candidates": [
                {
                    "chunk_id": c.metadata.chunk_id,
                    "document_id": c.metadata.document_id,
                    "title": c.metadata.title,
                    "section": c.metadata.section,
                    "page": c.metadata.page,
                    "score": round(c.score, 6),
                    "retrieval_source": c.retrieval_source,
                }
                for c in final
            ],
        }
        logger.info("retrieval completed", extra={
            "request_id": request_id, "latency_ms": elapsed_ms,
            "extra": {"strategy": strategy_name, "candidates": len(final)},
        })

        if db is not None:
            db.add(RetrievalTrace(
                request_id=request_id,
                query=query,
                classification=classification or "unclassified",
                pipeline_trace=trace,
            ))
            await db.commit()

        return SearchResult(
            request_id=request_id,
            query=query,
            chunks=final,
            parent_ids=parent_ids,
            pipeline_trace=trace,
        )

    async def fetch_parent_texts(self, parent_ids: list[str]) -> dict[str, str]:
        """Fetch full parent document text for a given list of parent IDs.

        Exposes this capability without requiring callers to violate encapsulation
        by reaching into the underlying store. The vector store is injected at
        construction time; strategies remain the only other consumer.
        """
        if self._vector_store is None:
            # Fallback for pipelines constructed without explicit injection
            # (tests, legacy call sites): use the default strategy's store.
            store = self._strategies.default._store
        else:
            store = self._vector_store
        return await store.fetch_parent_texts(parent_ids)
