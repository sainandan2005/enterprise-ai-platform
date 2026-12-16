"""Context engineering (FR-018; SAD section 28).

The LLM never receives raw retrieval output. This layer deduplicates,
optionally expands parent context, trims to configured limits, preserves
ordering, and attaches citations.
"""
import re

import tiktoken

from app.config import get_settings
from app.models.schemas import Citation, RetrievedChunk

_WORD_OVERLAP = 0.85


def _token_count(enc, text: str) -> int:
    return len(enc.encode(text))


def _near_duplicate(a: str, b: str) -> bool:
    sa, sb = set(re.findall(r"[a-z0-9]+", a.lower())), set(re.findall(r"[a-z0-9]+", b.lower()))
    if not sa or not sb:
        return False
    return len(sa & sb) / min(len(sa), len(sb)) >= _WORD_OVERLAP


class ContextEngineer:
    """Selects, deduplicates, and orders evidence. Performs no retrieval."""

    def __init__(self, max_context_tokens: int | None = None, max_chunks: int | None = None):
        settings = get_settings()
        self._max_tokens = max_context_tokens or settings.max_context_tokens
        self._max_chunks = max_chunks or settings.max_chunks_in_context
        self._enc = tiktoken.get_encoding("cl100k_base")

    def build(
        self,
        chunks: list[RetrievedChunk],
        parent_texts: dict[str, str] | None = None,
    ) -> dict:
        parent_texts = parent_texts or {}

        # Highest-ranked evidence first (already reranked); drop near-duplicates.
        selected: list[RetrievedChunk] = []
        for chunk in chunks:
            if len(selected) >= self._max_chunks:
                break
            if any(_near_duplicate(chunk.text, kept.text) for kept in selected):
                continue
            selected.append(chunk)

        blocks: list[str] = []
        citations: list[Citation] = []
        sources: list[tuple[str, str]] = []
        tokens_used = 0
        for index, chunk in enumerate(selected, start=1):
            meta = chunk.metadata
            parent_id = meta.parent_id
            body = parent_texts.get(parent_id, chunk.text) if parent_id else chunk.text
            block = f"[Source {index}] {meta.title} — {meta.source}"
            if meta.section:
                block += f" (section: {meta.section})"
            if meta.page:
                block += f" (page {meta.page})"
            block += f"\n{body}"

            cost = _token_count(self._enc, block)
            if tokens_used + cost > self._max_tokens and blocks:
                break
            if not blocks and cost > self._max_tokens:
                encoded = self._enc.encode(block)[: self._max_tokens]
                block = self._enc.decode(encoded)
                cost = self._max_tokens
                # The first source was clipped; keep the text aligned with what
                # the model actually saw (the header is not part of the evidence).
                _, separator, truncated_body = block.partition("\n")
                if separator:
                    body = truncated_body
            tokens_used += cost
            blocks.append(block)
            sources.append((meta.chunk_id, body))
            citations.append(
                Citation(
                    document_id=meta.document_id,
                    chunk_id=meta.chunk_id,
                    title=meta.title,
                    source=meta.source,
                    section=meta.section,
                    page=meta.page,
                    excerpt=chunk.text[:240],
                )
            )

        return {
            "context": "\n\n---\n\n".join(blocks),
            "citations": citations,
            # Selected source texts in [Source N] order, after dedupe/trimming.
            "sources": sources,
            "chunks_used": len(blocks),
            "tokens_used": tokens_used,
        }
