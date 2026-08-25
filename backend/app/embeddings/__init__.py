"""Embedding provider interface + swappable implementations (FR-009, FR-010)."""
from abc import ABC, abstractmethod

import httpx

from app.config import get_settings
from app.observability import get_logger
from app.utils.errors import RetrievalFailed

logger = get_logger()


class EmbeddingProvider(ABC):
    """Stable interface — the rest of the system never knows which model is active."""

    @abstractmethod
    async def embed(self, text: str) -> list[float]:
        ...

    @abstractmethod
    async def embed_batch(self, texts: list[str]) -> list[list[float]]:
        ...

    @property
    @abstractmethod
    def dimension(self) -> int:
        ...


class HttpEmbeddingProvider(EmbeddingProvider):
    """Calls the isolated embedding microservice (SAD section 20)."""

    def __init__(self, base_url: str | None = None, client: httpx.AsyncClient | None = None):
        settings = get_settings()
        self._base_url = (base_url or settings.embedding_service_url).rstrip("/")
        self._batch_size = settings.embedding_batch_size
        self._dimension = settings.embedding_dimension
        self._client = client

    @property
    def dimension(self) -> int:
        return self._dimension

    async def embed(self, text: str) -> list[float]:
        vectors = await self.embed_batch([text])
        return vectors[0]

    async def embed_batch(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        vectors: list[list[float]] = []
        async def _run_batch(c):
            for start in range(0, len(texts), self._batch_size):
                batch = texts[start : start + self._batch_size]
                try:
                    response = await c.post(f"{self._base_url}/embed", json={"texts": batch}, timeout=120.0)
                    response.raise_for_status()
                except httpx.HTTPError as exc:
                    raise RetrievalFailed(f"Embedding service error: {exc}") from exc
                payload = response.json()
                vectors.extend(payload["embeddings"])
                logger.info("embeddings generated", extra={"extra": {"batch": len(batch)}})

        if self._client:
            await _run_batch(self._client)
        else:
            async with httpx.AsyncClient(timeout=120.0) as client:
                await _run_batch(client)
        return vectors


class EmbeddingProviderFactory:
    """Configuration-driven provider selection (FR-010)."""

    @staticmethod
    def create(client: httpx.AsyncClient | None = None) -> EmbeddingProvider:
        return HttpEmbeddingProvider(client=client)
