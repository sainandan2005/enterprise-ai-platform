"""Query Enhancement subsystem (milestone: Retrieval Enhancement; SAD §26).

Four opt-in stages, each behind an interface so they can be replaced
independently. All are configuration-driven through settings flags.
"""
from abc import ABC, abstractmethod

from app.config import get_settings
from app.observability import get_logger
from app.tools.llm import LLMProvider

logger = get_logger()


# ---------------------------------------------------------------------------
# Abstractions — every stage exposes its own small interface (DIP)
# ---------------------------------------------------------------------------


class QueryRewriter(ABC):
    """Normalize user queries into a cleaner retrieval form without changing intent."""

    @abstractmethod
    async def rewrite(self, query: str) -> str:
        ...


class QueryExpander(ABC):
    """Augment the query with synonyms/related terminology without changing intent."""

    @abstractmethod
    async def expand(self, query: str) -> str:
        ...


class MultiQueryGenerator(ABC):
    """Produce additional semantically-related search queries."""

    @abstractmethod
    async def generate(self, query: str, max_count: int) -> list[str]:
        ...


class HydeGenerator(ABC):
    """Produce a hypothetical answer passage used purely as the search vehicle."""

    @abstractmethod
    async def generate(self, query: str) -> str:
        ...


# ---------------------------------------------------------------------------
# LLM-backed implementations (each degrades to the original query when offline)
# ---------------------------------------------------------------------------


class LLMQueryRewriter(QueryRewriter):
    PROMPT = (
        "Rewrite the following user question as a single, clear, standalone search query "
        "for an enterprise knowledge base. Output ONLY the rewritten query, nothing else.\n\n"
        "Question: {query}"
    )

    def __init__(self, llm: LLMProvider):
        self._llm = llm

    async def rewrite(self, query: str) -> str:
        clean = query.strip()
        try:
            rewritten = (await self._llm.complete(
                "You rewrite queries for retrieval without changing intent.",
                self.PROMPT.format(query=clean),
            )).strip().strip('"')
            return rewritten or clean
        except Exception as exc:
            logger.info("query rewrite skipped",
                        extra={"extra": {"reason": str(exc)}})
            return clean


class LLMQueryExpander(QueryExpander):
    PROMPT = (
        "Add up to 8 related enterprise-vocabulary terms (synonyms, alternate phrasings) "
        "to this search query. Output a single space-separated string containing the "
        "original query followed by the new terms. No commentary.\n\nQuery: {query}"
    )

    async def expand(self, query: str) -> str:
        try:
            extra = (await self._llm.complete(
                "You expand queries with synonyms without changing intent.",
                self.PROMPT.format(query=query),
            )).strip()
            merged = f"{query} {extra}".strip()
            return merged if merged and merged != query else query
        except Exception as exc:
            logger.info("query expansion skipped", extra={"extra": {"reason": str(exc)}})
            return query

    def __init__(self, llm: LLMProvider):
        self._llm = llm


class LLMMultiQueryGenerator(MultiQueryGenerator):
    PROMPT = (
        "Generate {count} alternative phrasings of this question for semantic retrieval. "
        "Output ONLY the phrasings, one per line. Do not repeat the original.\n\n"
        "Question: {query}"
    )

    async def generate(self, query: str, max_count: int) -> list[str]:
        if max_count < 1:
            return []
        try:
            raw = await self._llm.complete(
                "You rephrase questions while preserving meaning.",
                self.PROMPT.format(query=query, count=max_count),
            )
            variants = [
                line.strip("-• \t").strip()
                for line in raw.splitlines()
                if line.strip() and line.strip("-• \t").strip() != query
            ][:max_count]
            return [query] + variants
        except Exception as exc:
            logger.info("multi-query skipped", extra={"extra": {"reason": str(exc)}})
            return [query]

    def __init__(self, llm: LLMProvider):
        self._llm = llm


class HydeGeneratorImpl(HydeGenerator):
    PROMPT = (
        "Write a short factual-sounding passage that would answer this question. "
        "This passage is used ONLY as a semantic search query, never shown to the user. "
        "Output ONLY the passage, no markdown, no preamble.\n\nQuestion: {query}"
    )

    async def generate(self, query: str) -> str:
        try:
            passage = (await self._llm.complete(
                "You produce hypothetical answer passages for retrieval.",
                self.PROMPT.format(query=query),
            )).strip()
            return passage or query
        except Exception as exc:
            logger.info("hyde skipped", extra={"extra": {"reason": str(exc)}})
            return query

    def __init__(self, llm: LLMProvider):
        self._llm = llm


# ---------------------------------------------------------------------------
# Orchestrator — consumes the interfaces, honors configuration
# ---------------------------------------------------------------------------


class QueryEnhancer:
    """Applies whichever enhancement stages are enabled. Returns a structured
    report so the explain endpoint can surface every decision."""

    def __init__(
        self,
        rewriter: QueryRewriter | None = None,
        expander: QueryExpander | None = None,
        multi_query: MultiQueryGenerator | None = None,
        hyde: HydeGenerator | None = None,
    ):
        self._rewriter = rewriter
        self._expander = expander
        self._multi_query = multi_query
        self._hyde = hyde

    async def enhance(self, query: str) -> dict:
        """Return dict with: original, queries, techniques, rewritten/expanded/hyde
        (present only when the corresponding stage ran)."""
        settings = get_settings()
        report: dict = {
            "original": query,
            "queries": [query],
            "techniques": [],
        }

        working = query

        if settings.query_rewrite_enabled and self._rewriter is not None:
            working = await self._rewriter.rewrite(working)
            report["rewritten"] = working
            report["techniques"].append("rewrite")

        if settings.query_expansion_enabled and self._expander is not None:
            working = await self._expander.expand(working)
            report["expanded"] = working
            report["techniques"].append("expansion")

        if settings.multi_query_enabled and self._multi_query is not None:
            variants = await self._multi_query.generate(working, settings.max_multi_queries)
            report["queries"] = variants
            report["techniques"].append("multi_query")
            report["multi_queries"] = variants[1:]
        else:
            report["queries"] = [working]

        if settings.hyde_enabled and self._hyde is not None:
            hyde_passages = [await self._hyde.generate(q) for q in report["queries"]]
            report["hyde"] = hyde_passages
            report["queries"] = hyde_passages
            report["techniques"].append("hyde")

        return report


# ---------------------------------------------------------------------------
# Factory — wires the enhancer based on currently-configured dependencies
# ---------------------------------------------------------------------------


class QueryEnhancerFactory:
    """Configuration-driven construction. Any stage can be None (disabled)."""

    @staticmethod
    def create(llm: LLMProvider) -> QueryEnhancer:
        from app.config import get_settings

        settings = get_settings()
        return QueryEnhancer(
            rewriter=LLMQueryRewriter(llm) if settings.query_rewrite_enabled else None,
            expander=LLMQueryExpander(llm) if settings.query_expansion_enabled else None,
            multi_query=LLMMultiQueryGenerator(llm) if settings.multi_query_enabled else None,
            hyde=HydeGeneratorImpl(llm) if settings.hyde_enabled else None,
        )


__all__ = [
    "QueryRewriter",
    "QueryExpander",
    "MultiQueryGenerator",
    "HydeGenerator",
    "LLMQueryRewriter",
    "LLMQueryExpander",
    "LLMMultiQueryGenerator",
    "HydeGeneratorImpl",
    "QueryEnhancer",
    "QueryEnhancerFactory",
]
