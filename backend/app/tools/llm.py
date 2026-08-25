"""Groq LLM client (LLM provider is replaceable — SAD section 2/Loose Coupling)."""
import time
from abc import ABC, abstractmethod
from collections.abc import AsyncIterator

import httpx

from app.config import get_settings
from app.observability import get_logger
from app.observability.metrics import llm_latency, llm_tokens
from app.utils.errors import LLMError

logger = get_logger()

GROQ_CHAT_URL = "https://api.groq.com/openai/v1/chat/completions"


class LLMProvider(ABC):
    """Stable LLM interface: generation only — never search, plan, or truth."""

    @abstractmethod
    async def complete(self, system: str, user: str, temperature: float = 0.2) -> str:
        ...

    @abstractmethod
    async def stream(self, system: str, user: str, temperature: float = 0.2) -> AsyncIterator[str]:
        yield  # pragma: no cover


class GroqLLM(LLMProvider):
    def __init__(self, api_key: str | None = None, model: str | None = None, client: httpx.AsyncClient | None = None):
        settings = get_settings()
        self._api_key = api_key or settings.groq_api_key
        self._model = model or settings.groq_model
        self._client = client

    def _headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self._api_key}", "Content-Type": "application/json"}

    async def complete(self, system: str, user: str, temperature: float = 0.2) -> str:
        start = time.perf_counter()
        payload = {
            "model": self._model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "temperature": temperature,
        }
        try:
            if self._client:
                response = await self._client.post(GROQ_CHAT_URL, headers=self._headers(), json=payload, timeout=60.0)
            else:
                async with httpx.AsyncClient(timeout=60.0) as client:
                    response = await client.post(GROQ_CHAT_URL, headers=self._headers(), json=payload)
            response.raise_for_status()
        except httpx.HTTPError as exc:
            raise LLMError(f"Groq API error: {exc}") from exc

        body = response.json()
        latency = time.perf_counter() - start
        usage = body.get("usage", {})
        llm_tokens.labels(kind="prompt").inc(usage.get("prompt_tokens", 0))
        llm_tokens.labels(kind="completion").inc(usage.get("completion_tokens", 0))
        llm_latency.observe(latency)
        logger.info("llm response received", extra={"latency_ms": int(latency * 1000)})
        return body["choices"][0]["message"]["content"]

    async def stream(self, system: str, user: str, temperature: float = 0.2) -> AsyncIterator[str]:
        payload = {
            "model": self._model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "temperature": temperature,
            "stream": True,
        }
        import json

        async def _process_stream(resp):
            async for line in resp.aiter_lines():
                if not line.startswith("data:"):
                    continue
                data = line[len("data:"):].strip()
                if data == "[DONE]":
                    break
                try:
                    chunk = json.loads(data)
                    delta = chunk["choices"][0].get("delta", {}).get("content")
                    if delta:
                        yield delta
                except (KeyError, json.JSONDecodeError):
                    continue

        try:
            if self._client:
                async with self._client.stream(
                    "POST", GROQ_CHAT_URL, headers=self._headers(), json=payload, timeout=120.0
                ) as resp:
                    if resp.status_code >= 400:
                        await resp.aread()
                        logger.error(f"Groq API Error {resp.status_code}: {resp.text}")
                        raise httpx.HTTPStatusError(f"Error {resp.status_code}: {resp.text}", request=resp.request, response=resp)
                    async for chunk in _process_stream(resp):
                        yield chunk
            else:
                async with httpx.AsyncClient(timeout=120.0) as client:
                    async with client.stream(
                        "POST", GROQ_CHAT_URL, headers=self._headers(), json=payload
                    ) as resp:
                        if resp.status_code >= 400:
                            await resp.aread()
                            logger.error(f"Groq API Error {resp.status_code}: {resp.text}")
                            raise httpx.HTTPStatusError(f"Error {resp.status_code}: {resp.text}", request=resp.request, response=resp)
                        async for chunk in _process_stream(resp):
                            yield chunk
        except httpx.HTTPError as exc:
            logger.error(f"Groq streaming error: {exc}")
            raise LLMError(f"Groq streaming error: {exc}") from exc


class LLMFactory:
    @staticmethod
    def create(client: httpx.AsyncClient | None = None) -> LLMProvider:
        return GroqLLM(client=client)
