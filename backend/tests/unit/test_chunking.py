"""Unit tests for the chunking framework (FR-006, FR-007)."""
import uuid

import pytest

from app.models.schemas import ChunkMetadata
from app.rag.chunking import ChunkingStrategy, ChunkingStrategyFactory, RecursiveTokenChunker
from app.utils.errors import ValidationError


def _meta() -> ChunkMetadata:
    return ChunkMetadata(
        document_id="doc-1", chunk_id="", title="Test Doc", source="test.md",
        department="HR", allowed_roles=["Administrator", "HR"],
    )


class TestRecursiveTokenChunker:
    def test_small_document_single_chunk(self):
        chunker = RecursiveTokenChunker(chunk_size=128, chunk_overlap=16)
        chunks = chunker.create_chunks("A short paragraph about leave policy.", _meta())
        assert len(chunks) == 1
        assert chunks[0].metadata.document_id == "doc-1"
        assert chunks[0].metadata.parent_id  # parent mapping always present (FR-016)

    def test_large_document_splits_with_overlap(self):
        body = " ".join(f"token{i}" for i in range(600))
        chunker = RecursiveTokenChunker(chunk_size=128, chunk_overlap=32)
        chunks = chunker.create_chunks(body, _meta())
        assert len(chunks) > 2

    def test_headings_become_sections(self):
        text = "# Leave Policy\n\nAnnual leave is 20 days.\n\n## Remote Work\n\nTwo days per week."
        chunker = RecursiveTokenChunker(chunk_size=256, chunk_overlap=16)
        chunks = chunker.create_chunks(text, _meta())
        sections = {c.metadata.section for c in chunks}
        assert "Leave Policy" in sections or "Remote Work" in sections

    def test_chunk_metadata_fields_populated(self):
        chunker = RecursiveTokenChunker(chunk_size=128, chunk_overlap=16)
        chunk = chunker.create_chunks("Policy text", _meta())[0]
        metadata = chunk.metadata
        assert metadata.chunk_id
        assert metadata.title == "Test Doc"
        assert metadata.security_level == "Internal"
        assert metadata.language == "en"

    def test_invalid_overlap_rejected(self):
        with pytest.raises(ValidationError):
            RecursiveTokenChunker(chunk_size=64, chunk_overlap=64)


class TestChunkingStrategyFactory:
    def test_default_strategy_from_config(self):
        strategy = ChunkingStrategyFactory.create()
        assert isinstance(strategy, RecursiveTokenChunker)

    def test_unknown_strategy_rejected(self, monkeypatch):
        from app.config import get_settings

        get_settings.cache_clear()
        monkeypatch.setenv("CHUNKING_STRATEGY", "nonexistent")
        get_settings.cache_clear()
        with pytest.raises(ValidationError):
            ChunkingStrategyFactory.create()
        monkeypatch.delenv("CHUNKING_STRATEGY")
        get_settings.cache_clear()

    def test_strategy_registry_extensible(self):
        class Dummy(ChunkingStrategy):
            def create_chunks(self, text, metadata):
                return []

        ChunkingStrategyFactory.register("dummy", Dummy)
        assert ChunkingStrategyFactory._registry["dummy"] is Dummy
