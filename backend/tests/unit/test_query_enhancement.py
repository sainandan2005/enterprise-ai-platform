"""Unit tests for the query enhancement subsystem (milestone 9)."""
import pytest

from app.models.schemas import ChunkMetadata
from app.rag.query_enhancement import (
    HydeGeneratorImpl,
    LLMMultiQueryGenerator,
    LLMQueryExpander,
    LLMQueryRewriter,
    QueryEnhancer,
)
from app.utils.errors import ValidationError


class ScriptedLLM:
    """Deterministic LLM stand-in keyed by prompt content."""

    def __init__(self, script: dict[str, str] | None = None, behavior: str = "ok"):
        self.script = script or {}
        self.behavior = behavior
        self.calls: list[tuple[str, str]] = []

    async def complete(self, system: str, user: str, temperature: float = 0.2) -> str:
        self.calls.append((system, user))
        if self.behavior == "error":
            raise RuntimeError("offline")
        for key, value in self.script.items():
            if key.lower() in user.lower():
                return value
        return "Generated"


class TestQueryRewriter:
    @pytest.mark.asyncio
    async def test_rewrite_uses_llm(self):
        llm = ScriptedLLM({"annual leave": "How many annual leave days does the company provide?"})
        rewritten = await LLMQueryRewriter(llm).rewrite("annual leave days?")
        assert rewritten == "How many annual leave days does the company provide?"

    @pytest.mark.asyncio
    async def test_fallback_passthrough_when_llm_fails(self):
        llm = ScriptedLLM(behavior="error")
        rewritten = await LLMQueryRewriter(llm).rewrite("  hello?  ")
        assert rewritten == "hello?"  # stripped but otherwise unchanged


class TestQueryExpander:
    @pytest.mark.asyncio
    async def test_appends_synonyms(self):
        llm = ScriptedLLM({"expense": "reimbursement outlay cost"})
        expanded = await LLMQueryExpander(llm).expand("expense policy")
        assert expanded.startswith("expense policy")
        assert "reimbursement" in expanded


class TestMultiQueryGenerator:
    @pytest.mark.asyncio
    async def test_generates_alternatives_and_includes_original(self):
        llm = ScriptedLLM({"leave": "How many leave days?\nWhat is the PTO policy?\nVacation allowance?"})
        variants = await LLMMultiQueryGenerator(llm).generate("leave policy?", max_count=2)
        assert variants[0] == "leave policy?"
        assert len(variants) == 3

    @pytest.mark.asyncio
    async def test_respects_max_multi_queries(self):
        llm = ScriptedLLM({"leave": "one\ntwo\nthree\nfour"})
        variants = await LLMMultiQueryGenerator(llm).generate("leave?", max_count=2)
        assert len(variants) <= 3  # original + 2 alternates


class TestHydeGenerator:
    @pytest.mark.asyncio
    async def test_generates_passage(self):
        llm = ScriptedLLM({"hybrid work": "Employees may split their week between home and office."})
        passage = await HydeGeneratorImpl(llm).generate("What is the hybrid work policy?")
        assert "home and office" in passage

    @pytest.mark.asyncio
    async def test_fallback_to_query_on_error(self):
        llm = ScriptedLLM(behavior="error")
        assert await HydeGeneratorImpl(llm).generate("any question") == "any question"


class TestQueryEnhancerOrchestration:
    @pytest.mark.asyncio
    async def test_all_stages_default_off(self, monkeypatch):
        from app.config import get_settings
        get_settings.cache_clear()
        monkeypatch.delenv("QUERY_REWRITE_ENABLED", raising=False)

        enhancer = QueryEnhancer(
            rewriter=LLMQueryRewriter(ScriptedLLM()),
            expander=LLMQueryExpander(ScriptedLLM()),
            multi_query=LLMMultiQueryGenerator(ScriptedLLM()),
            hyde=HydeGeneratorImpl(ScriptedLLM()),
        )
        report = await enhancer.enhance("what is the leave policy?")
        assert report["techniques"] == []
        assert report["queries"] == ["what is the leave policy?"]
        get_settings.cache_clear()

    @pytest.mark.asyncio
    async def test_all_stages_on(self, monkeypatch):
        from app.config import get_settings
        get_settings.cache_clear()
        for flag in ("QUERY_REWRITE_ENABLED", "QUERY_EXPANSION_ENABLED",
                     "MULTI_QUERY_ENABLED", "HYDE_ENABLED"):
            monkeypatch.setenv(flag, "true")
        get_settings.cache_clear()

        llm = ScriptedLLM({
            "alternative phrasings": "alt one\nalt two",
            "rewrite": "clearer query",
            "expand": "clearer query synonym",
            "hypo": "imagined answer passage",
            "hyde": "imagined answer passage",
            "imagined": "imagined answer passage",
        })
        enhancer = QueryEnhancer(
            rewriter=LLMQueryRewriter(llm),
            expander=LLMQueryExpander(llm),
            multi_query=LLMMultiQueryGenerator(llm),
            hyde=HydeGeneratorImpl(llm),
        )
        report = await enhancer.enhance("policy?")
        assert "rewrite" in report["techniques"]
        assert "expansion" in report["techniques"]
        assert "multi_query" in report["techniques"]
        assert "hyde" in report["techniques"]
        assert "rewritten" in report
        assert "expanded" in report
        assert "multi_queries" in report
        assert report["queries"] != ["policy?"]
        get_settings.cache_clear()
