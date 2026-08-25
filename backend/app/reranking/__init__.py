"""Re-ranking framework (FR-017; SAD section 27). Retrieval maximizes recall;
re-ranking maximizes precision. The two responsibilities stay separate."""
import time
from abc import ABC, abstractmethod

import httpx

from app.config import get_settings
from app.models.schemas import RetrievedChunk
from app.observability import get_logger
from app.observability.metrics import reranking_latency
from app.utils.errors import RerankingFailed

logger = get_logger()


class Reranker(ABC):
    """Stable reranker interface — pipelines depend on this, not implementations."""

    @abstractmethod
    async def rerank(
        self, query: str, candidates: list[RetrievedChunk], top_k: int
    ) -> list[RetrievedChunk]:
        ...


class HttpCrossEncoderReranker(Reranker):
    """Delegates scoring to the isolated reranker microservice (BGE reranker)."""

    def __init__(self, base_url: str | None = None, client: httpx.AsyncClient | None = None):
        settings = get_settings()
        self._base_url = (base_url or settings.reranker_service_url).rstrip("/")
        self._client = client

    async def rerank(
        self, query: str, candidates: list[RetrievedChunk], top_k: int
    ) -> list[RetrievedChunk]:
        if not candidates:
            return []
        start = time.perf_counter()
        try:
            if self._client:
                response = await self._client.post(
                    f"{self._base_url}/rerank",
                    json={"query": query, "candidates": [c.text for c in candidates]},
                    timeout=120.0
                )
            else:
                async with httpx.AsyncClient(timeout=120.0) as client:
                    response = await client.post(
                        f"{self._base_url}/rerank",
                        json={"query": query, "candidates": [c.text for c in candidates]},
                    )
            response.raise_for_status()
        except httpx.HTTPError as exc:
            raise RerankingFailed(f"Reranker service error: {exc}") from exc

        results = response.json()["results"]
        ranked: list[RetrievedChunk] = [
            candidates[item["index"]].model_copy(update={"score": item["score"]})
            for item in results[:top_k]
        ]
        reranking_latency.observe(time.perf_counter() - start)
        logger.info(
            "reranking completed",
            extra={"extra": {"candidates": len(candidates), "selected": len(ranked)}},
        )
        return ranked


class NoOpReranker(Reranker):
    """Pass-through reranker used when the reranker service is disabled."""

    async def rerank(
        self, query: str, candidates: list[RetrievedChunk], top_k: int
    ) -> list[RetrievedChunk]:
        return candidates[:top_k]


class RerankerFactory:
    @staticmethod
    def create(client: httpx.AsyncClient | None = None) -> Reranker:
        return HttpCrossEncoderReranker(client=client)
