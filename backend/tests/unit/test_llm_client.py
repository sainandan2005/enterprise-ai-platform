"""Unit tests for the OpenAI-compatible LLM client (no network)."""
import asyncio
import json

import httpx
import pytest

from app.tools import llm as llm_module
from app.tools.llm import OpenAICompatibleLLM, rate_limit_delay
from app.utils.errors import LLMError

_OK_BODY = {
    "choices": [{"message": {"content": "answer"}}],
    "usage": {"prompt_tokens": 10, "completion_tokens": 2},
}

TEST_BASE_URL = "https://llm.example.test/v1"


def _client(responses: list[httpx.Response]) -> httpx.AsyncClient:
    queue = list(responses)

    def handler(request: httpx.Request) -> httpx.Response:
        return queue.pop(0)

    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


def _run(llm: OpenAICompatibleLLM) -> str:
    return asyncio.run(llm.complete("system", "user"))


@pytest.fixture
def sleeps(monkeypatch) -> list[float]:
    recorded: list[float] = []

    async def fake_sleep(delay: float) -> None:
        recorded.append(delay)

    monkeypatch.setattr(llm_module.asyncio, "sleep", fake_sleep)
    return recorded


def test_retries_after_rate_limit_and_returns_the_answer(sleeps):
    llm = OpenAICompatibleLLM(
        api_key="k",
        model="m",
        base_url=TEST_BASE_URL,
        client=_client([httpx.Response(429, headers={"retry-after": "2"}), httpx.Response(200, json=_OK_BODY)]),
    )
    assert _run(llm) == "answer"
    assert sleeps == [2.5]


def test_uses_token_window_reset_header_when_no_retry_after(sleeps):
    llm = OpenAICompatibleLLM(
        api_key="k",
        model="m",
        base_url=TEST_BASE_URL,
        client=_client(
            [httpx.Response(429, headers={"x-ratelimit-reset-tokens": "8.257s"}), httpx.Response(200, json=_OK_BODY)]
        ),
    )
    assert _run(llm) == "answer"
    assert sleeps == [pytest.approx(8.757)]


def test_gives_up_after_the_retry_budget(sleeps):
    llm = OpenAICompatibleLLM(api_key="k", model="m", base_url=TEST_BASE_URL, client=_client([httpx.Response(429) for _ in range(5)]))
    with pytest.raises(LLMError, match="429"):
        _run(llm)
    assert len(sleeps) == llm_module.MAX_RATE_LIMIT_RETRIES


def test_daily_cap_fails_fast_instead_of_waiting_hours(sleeps):
    # Some providers answer 429 with a daily token cap; retrying that four
    # times stalls a run for minutes per call and then fails anyway.
    body = (
        '{"error":{"message":"Rate limit reached ... on tokens per day (TPD): '
        'Limit 200000, Used 199773, Requested 18287. Please try again in 2h10m1.92s."}}'
    )
    llm = OpenAICompatibleLLM(
        api_key="k",
        model="m",
        base_url=TEST_BASE_URL,
        client=_client([httpx.Response(429, text=body, headers={"retry-after": "7801"})]),
    )
    with pytest.raises(LLMError, match="daily token limit"):
        _run(llm)
    assert sleeps == []


def test_per_minute_cap_is_still_retried(sleeps):
    body = '{"error":{"message":"Rate limit reached ... on tokens per minute (TPM)"}}'
    llm = OpenAICompatibleLLM(
        api_key="k",
        model="m",
        base_url=TEST_BASE_URL,
        client=_client([
            httpx.Response(429, text=body, headers={"retry-after": "2"}),
            httpx.Response(200, json=_OK_BODY),
        ]),
    )
    assert _run(llm) == "answer"
    assert sleeps == [2.5]


def test_other_errors_are_not_retried(sleeps):
    llm = OpenAICompatibleLLM(
        api_key="k",
        model="m",
        base_url=TEST_BASE_URL,
        client=_client([httpx.Response(500, text="boom"), httpx.Response(200, json=_OK_BODY)]),
    )
    with pytest.raises(LLMError, match="500"):
        _run(llm)
    assert sleeps == []


def test_default_backoff_grows_and_is_capped():
    bare = httpx.Response(429)
    assert rate_limit_delay(bare, 0) == pytest.approx(10.5)
    assert rate_limit_delay(bare, 3) == pytest.approx(40.5)
    assert rate_limit_delay(bare, 10) == llm_module.MAX_RATE_LIMIT_DELAY
    assert rate_limit_delay(httpx.Response(429, headers={"retry-after": "0"}), 0) == pytest.approx(1.0)


def test_a_completion_records_its_usage_on_the_process_meter():
    llm_module.usage_meter.reset()
    llm = OpenAICompatibleLLM(api_key="k", model="m", base_url=TEST_BASE_URL, client=_client([httpx.Response(200, json=_OK_BODY)]))
    _run(llm)
    assert llm_module.usage_meter.snapshot() == {
        "calls": 1,
        "prompt_tokens": 10,
        "completion_tokens": 2,
        "total_tokens": 12,
        "calls_without_usage": 0,
    }


def test_usage_accumulates_across_calls_and_clients():
    """A run uses more than one client: the service answers, the agent classifies."""
    llm_module.usage_meter.reset()
    body = {"choices": [{"message": {"content": "a"}}],
            "usage": {"prompt_tokens": 100, "completion_tokens": 20}}
    answering = OpenAICompatibleLLM(api_key="k", model="m", base_url=TEST_BASE_URL, client=_client([httpx.Response(200, json=body)]))
    classifying = OpenAICompatibleLLM(api_key="k", model="m", base_url=TEST_BASE_URL, client=_client([httpx.Response(200, json=body)]))
    _run(answering)
    _run(classifying)
    snapshot = llm_module.usage_meter.snapshot()
    assert snapshot["calls"] == 2
    assert snapshot["total_tokens"] == 240


def test_custom_base_url_is_used_for_complete_and_stream():
    """An OpenAI-compatible provider can be selected with LLM_BASE_URL."""
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(str(request.url))
        payload = json.loads(request.content)
        if payload.get("stream"):
            return httpx.Response(
                200,
                text=(
                    'data: {"choices":[{"delta":{"content":"hi"}}]}\n\n'
                    # Some OpenAI-compatible gateways finish with a usage-only
                    # frame whose choices list is empty.
                    'data: {"choices":[],"usage":{"prompt_tokens":3,"completion_tokens":1}}\n\n'
                    'data: [DONE]\n\n'
                ),
                headers={"content-type": "text/event-stream"},
            )
        return httpx.Response(200, json=_OK_BODY)

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    llm = OpenAICompatibleLLM(
        api_key="k",
        model="some-model",
        base_url=TEST_BASE_URL,
        client=client,
    )
    assert _run(llm) == "answer"

    async def collect() -> list[str]:
        return [chunk async for chunk in llm.stream("system", "user")]

    assert asyncio.run(collect()) == ["hi"]
    assert seen == [f"{TEST_BASE_URL}/chat/completions"] * 2


def test_unconfigured_client_fails_with_an_actionable_error():
    llm = OpenAICompatibleLLM(
        api_key="", model="", base_url="", client=_client([]),
    )
    with pytest.raises(LLMError, match="LLM_API_KEY"):
        _run(llm)


def test_base_url_is_read_from_environment(monkeypatch):
    from app.config import get_settings

    monkeypatch.setenv("LLM_BASE_URL", "https://llm.example.test/v1/")
    get_settings.cache_clear()
    try:
        assert get_settings().llm_base_url.rstrip("/") == "https://llm.example.test/v1"
    finally:
        monkeypatch.delenv("LLM_BASE_URL", raising=False)
        get_settings.cache_clear()


def test_a_response_without_usage_is_counted_as_incomplete_not_as_zero():
    llm_module.usage_meter.reset()
    bare = {"choices": [{"message": {"content": "a"}}]}
    llm = OpenAICompatibleLLM(api_key="k", model="m", base_url=TEST_BASE_URL, client=_client(
        [httpx.Response(200, json=_OK_BODY), httpx.Response(200, json=bare)]
    ))
    _run(llm)
    assert llm.last_usage["total_tokens"] == 12
    _run(llm)
    # Not the previous call's numbers carried forward, and not silent zero.
    assert llm.last_usage is None
    snapshot = llm_module.usage_meter.snapshot()
    assert snapshot["calls"] == 2
    assert snapshot["calls_without_usage"] == 1
    assert snapshot["total_tokens"] == 12
