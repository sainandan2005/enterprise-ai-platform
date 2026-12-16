"""OpenAI-compatible chat client (SAD section 2/Loose Coupling).

The endpoint, key, and model come from ``LLM_BASE_URL``, ``LLM_API_KEY``, and
``LLM_MODEL``. No vendor, model, or quota is assumed, so the provider can be
switched from ``.env`` without code changes.
"""
import asyncio
import time
from abc import ABC, abstractmethod
from collections.abc import AsyncIterator

import httpx

from app.config import get_settings
from app.observability import get_logger
from app.observability.metrics import llm_latency, llm_tokens
from app.utils.errors import LLMError

logger = get_logger()

RATE_LIMIT_STATUS = 429
MAX_RATE_LIMIT_RETRIES = 4
DEFAULT_RATE_LIMIT_DELAY = 10.0
MAX_RATE_LIMIT_DELAY = 60.0


def _seconds(header: str | None) -> float | None:
    """Parse common duration headers (`8.257s`, `1m30s`, `1h2m3.5s`)."""
    if not header:
        return None
    header = header.strip()
    total = 0.0
    number = ""
    for char in header:
        if char.isdigit() or char == ".":
            number += char
            continue
        if not number:
            return None
        value = float(number)
        number = ""
        if char == "h":
            total += value * 3600
        elif char == "m":
            total += value * 60
        elif char == "s":
            total += value
        else:
            return None
    if number:
        total += float(number)
    return total


def is_daily_limit(response: httpx.Response) -> bool:
    """True when a 429 is the daily token cap rather than the per-minute one.

    The two need opposite handling: a minute window refills in seconds and is
    worth waiting for, while a spent day only refills on the provider's clock.
    This is a heuristic over common provider wording (``tokens per day``,
    ``TPD``); providers that do not advertise a daily cap fall back to the
    bounded retry path.
    """
    try:
        body = response.text.lower()
    except Exception:  # noqa: BLE001 - a body we cannot read is not a daily cap
        return False
    return "per day" in body or "(tpd)" in body


def rate_limit_delay(response: httpx.Response, attempt: int) -> float:
    """How long to wait before retrying a 429: the provider's own advice if given."""
    delay = _seconds(response.headers.get("retry-after"))
    if delay is None:
        delay = _seconds(response.headers.get("x-ratelimit-reset-tokens"))
    if delay is None:
        delay = DEFAULT_RATE_LIMIT_DELAY * (attempt + 1)
    # A token window that is about to refill still needs a beat before the retry.
    return min(max(delay, 0.5) + 0.5, MAX_RATE_LIMIT_DELAY)


class UsageMeter:
    """Token accounting summed over every completion this process makes.

    ``last_usage`` describes a single call. A measured run needs the total, which
    is a different number and a larger one: an evaluation answers each question
    and also classifies it, and the classifier has its own client instance. A
    module-level meter is enough because an evaluation run is sequential; a
    caller measures a run by taking a snapshot before and after it.
    """

    def __init__(self) -> None:
        self.reset()

    def reset(self) -> None:
        self.calls = 0
        self.prompt_tokens = 0
        self.completion_tokens = 0
        self.total_tokens = 0
        self.calls_without_usage = 0

    def record(self, usage: dict[str, int] | None) -> None:
        self.calls += 1
        if not usage:
            # Counted, not guessed: a total that silently omits a call is worse
            # than a total the caller knows is incomplete.
            self.calls_without_usage += 1
            return
        prompt = int(usage.get("prompt_tokens", 0))
        completion = int(usage.get("completion_tokens", 0))
        self.prompt_tokens += prompt
        self.completion_tokens += completion
        self.total_tokens += int(usage.get("total_tokens") or prompt + completion)

    def snapshot(self) -> dict[str, int]:
        return {
            "calls": self.calls,
            "prompt_tokens": self.prompt_tokens,
            "completion_tokens": self.completion_tokens,
            "total_tokens": self.total_tokens,
            "calls_without_usage": self.calls_without_usage,
        }


usage_meter = UsageMeter()


def usage_delta(before: dict[str, int], after: dict[str, int]) -> dict[str, int]:
    """Usage added between two snapshots of the same meter."""
    return {key: after[key] - before[key] for key in before}


class LLMProvider(ABC):
    """Stable LLM interface: generation only — never search, plan, or truth."""

    @abstractmethod
    async def complete(self, system: str, user: str, temperature: float = 0.2) -> str:
        ...

    @abstractmethod
    async def stream(self, system: str, user: str, temperature: float = 0.2) -> AsyncIterator[str]:
        yield  # pragma: no cover


class OpenAICompatibleLLM(LLMProvider):
    def __init__(
        self,
        api_key: str | None = None,
        model: str | None = None,
        client: httpx.AsyncClient | None = None,
        base_url: str | None = None,
    ):
        settings = get_settings()
        self._api_key = api_key if api_key is not None else settings.llm_api_key
        self._model = model if model is not None else settings.llm_model
        self._client = client
        self._base_url = (
            base_url if base_url is not None else settings.llm_base_url
        ).rstrip("/")
        self._chat_url = f"{self._base_url}/chat/completions" if self._base_url else ""
        # Token usage of the most recent completion, so a caller can cost a run
        # without the provider interface growing a second return value.
        # ``None`` until a call succeeds, and providers that do not report
        # usage are allowed to leave it unset.
        self.last_usage: dict[str, int] | None = None

    def _headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self._api_key}", "Content-Type": "application/json"}

    def _require_config(self) -> None:
        """Fail with an actionable message when the provider is not configured."""
        missing = []
        if not self._api_key:
            missing.append("LLM_API_KEY")
        if not self._model:
            missing.append("LLM_MODEL")
        if not self._base_url:
            missing.append("LLM_BASE_URL")
        if missing:
            raise LLMError(
                "LLM is not configured. Set " + ", ".join(missing) + " in .env "
                "(any OpenAI-compatible chat-completions endpoint works)."
            )

    async def _post_with_retry(self, client: httpx.AsyncClient, payload: dict) -> httpx.Response:
        """Providers may meter tokens per minute; a benchmark can burst past it.

        Retry a 429 after the window it names (or a fixed backoff) instead of
        turning the throttled call into a failed generation.
        """
        for attempt in range(MAX_RATE_LIMIT_RETRIES + 1):
            response = await client.post(self._chat_url, headers=self._headers(), json=payload, timeout=60.0)
            if response.status_code == RATE_LIMIT_STATUS and is_daily_limit(response):
                raise LLMError(
                    "LLM daily token limit exhausted: "
                    f"{response.text[:300]}"
                )
            if response.status_code != RATE_LIMIT_STATUS or attempt == MAX_RATE_LIMIT_RETRIES:
                response.raise_for_status()
                return response
            delay = rate_limit_delay(response, attempt)
            logger.warning(
                "llm rate limited; retrying",
                extra={"attempt": attempt + 1, "delay_s": round(delay, 2)},
            )
            await asyncio.sleep(delay)
        raise AssertionError("unreachable")

    async def complete(self, system: str, user: str, temperature: float = 0.2) -> str:
        self._require_config()
        start = time.perf_counter()
        # Cleared first: a provider that omits usage on this call must not inherit
        # the previous call's numbers and be costed twice.
        self.last_usage = None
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
                response = await self._post_with_retry(self._client, payload)
            else:
                async with httpx.AsyncClient(timeout=60.0) as client:
                    response = await self._post_with_retry(client, payload)
        except httpx.HTTPError as exc:
            raise LLMError(f"LLM API error: {exc}") from exc

        body = response.json()
        latency = time.perf_counter() - start
        usage = body.get("usage", {})
        if usage:
            prompt_tokens = int(usage.get("prompt_tokens", 0))
            completion_tokens = int(usage.get("completion_tokens", 0))
            self.last_usage = {
                "prompt_tokens": prompt_tokens,
                "completion_tokens": completion_tokens,
                "total_tokens": int(
                    usage.get("total_tokens") or prompt_tokens + completion_tokens
                ),
            }
        usage_meter.record(self.last_usage)
        llm_tokens.labels(kind="prompt").inc(usage.get("prompt_tokens", 0))
        llm_tokens.labels(kind="completion").inc(usage.get("completion_tokens", 0))
        llm_latency.observe(latency)
        logger.info("llm response received", extra={"latency_ms": int(latency * 1000)})
        return body["choices"][0]["message"]["content"]

    async def stream(self, system: str, user: str, temperature: float = 0.2) -> AsyncIterator[str]:
        self._require_config()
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
                    if not isinstance(chunk, dict):
                        continue
                    # OpenAI-compatible gateways may send usage-only frames
                    # (``choices: []``) at the end of a stream. Treat those as
                    # normal no-content frames instead of crashing the stream.
                    choices = chunk.get("choices") or []
                    if not choices:
                        continue
                    choice = choices[0] or {}
                    delta = (choice.get("delta") or {}).get("content")
                    if delta:
                        yield delta
                except (KeyError, TypeError, json.JSONDecodeError):
                    continue

        try:
            if self._client:
                async with self._client.stream(
                    "POST", self._chat_url, headers=self._headers(), json=payload, timeout=120.0
                ) as resp:
                    if resp.status_code >= 400:
                        await resp.aread()
                        logger.error(f"LLM API Error {resp.status_code}: {resp.text}")
                        raise httpx.HTTPStatusError(f"Error {resp.status_code}: {resp.text}", request=resp.request, response=resp)
                    async for chunk in _process_stream(resp):
                        yield chunk
            else:
                async with httpx.AsyncClient(timeout=120.0) as client:
                    async with client.stream(
                        "POST", self._chat_url, headers=self._headers(), json=payload
                    ) as resp:
                        if resp.status_code >= 400:
                            await resp.aread()
                            logger.error(f"LLM API Error {resp.status_code}: {resp.text}")
                            raise httpx.HTTPStatusError(f"Error {resp.status_code}: {resp.text}", request=resp.request, response=resp)
                        async for chunk in _process_stream(resp):
                            yield chunk
        except httpx.HTTPError as exc:
            logger.error(f"LLM streaming error: {exc}")
            raise LLMError(f"LLM streaming error: {exc}") from exc


class LLMFactory:
    @staticmethod
    def create(
        client: httpx.AsyncClient | None = None,
        *,
        api_key: str | None = None,
        model: str | None = None,
        base_url: str | None = None,
    ) -> LLMProvider:
        return OpenAICompatibleLLM(
            client=client, api_key=api_key, model=model, base_url=base_url,
        )
