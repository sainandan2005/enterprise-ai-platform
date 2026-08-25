"""Pluggable chunking framework (FR-006, FR-007; SAD section 17).

Chunking is a strategy interface: swapping implementations requires only a
configuration change — retrieval stays untouched.
"""
import re
import uuid
from abc import ABC, abstractmethod
from datetime import datetime, timezone

import tiktoken

from app.config import get_settings
from app.models.schemas import Chunk, ChunkMetadata
from app.utils.errors import ValidationError


class ChunkingStrategy(ABC):
    """Common interface every chunker implements."""

    @abstractmethod
    def create_chunks(self, text: str, metadata: ChunkMetadata,
                      page_map: dict[int, int] | None = None) -> list[Chunk]:
        ...


class RecursiveTokenChunker(ChunkingStrategy):
    """Token-based recursive chunker: paragraph/heading aware with parent-child mapping."""

    def __init__(self, chunk_size: int | None = None, chunk_overlap: int | None = None):
        settings = get_settings()
        self.chunk_size = chunk_size or settings.chunk_size
        self.chunk_overlap = chunk_overlap if chunk_overlap is not None else settings.chunk_overlap
        if self.chunk_overlap >= self.chunk_size:
            raise ValidationError("chunk_overlap must be smaller than chunk_size")
        self._enc = tiktoken.get_encoding("cl100k_base")

    # -- helpers ------------------------------------------------------------
    def _count_tokens(self, text: str) -> int:
        return len(self._enc.encode(text))

    def _split_by_tokens(self, text: str) -> list[str]:
        tokens = self._enc.encode(text)
        pieces: list[str] = []
        step = self.chunk_size - self.chunk_overlap
        for start in range(0, len(tokens), step):
            window = tokens[start : start + self.chunk_size]
            if not window:
                break
            pieces.append(self._enc.decode(window))
        return pieces

    @staticmethod
    def _structural_units(text: str) -> list[tuple[str | None, str, int]]:
        """Split text into (section_heading, block, char_offset) units preserving order."""
        units: list[tuple[str | None, str, int]] = []
        section: str | None = None
        cursor = 0
        for block in text.split("\n\n"):
            block = block.strip()
            if not block:
                cursor += 2
                continue
            char_offset = text.find(block, cursor)
            first_line = block.splitlines()[0].strip()
            if first_line.startswith("#"):
                section = first_line.lstrip("#").strip()
                remainder = "\n".join(block.splitlines()[1:]).strip()
                if remainder:
                    units.append((section, remainder, char_offset))
            else:
                units.append((section, block, char_offset))
            cursor = char_offset + len(block)
        return units

    # -- main entry ---------------------------------------------------------
    def create_chunks(self, text: str, metadata: ChunkMetadata,
                      page_map: dict[int, int] | None = None) -> list[Chunk]:
        page_map = page_map or {}
        units = self._structural_units(text)
        parents: list[tuple[str | None, int | None, str]] = []  # (section, page, text)
        current_section: str | None = None
        buffer = ""
        buffer_page: int | None = None

        def _page_at(pos: int) -> int | None:
            pages = [p for offset, p in sorted(page_map.items()) if offset <= pos]
            return pages[-1] if pages else None

        for section, block, offset in units:
            page_of_block = _page_at(offset) if page_map else None
            if section != current_section and buffer:
                parents.append((current_section, buffer_page, buffer))
                buffer = ""
                buffer_page = None
            current_section = section
            candidate = f"{buffer}\n\n{block}".strip() if buffer else block
            if self._count_tokens(candidate) <= self.chunk_size:
                if buffer_page is None:
                    buffer_page = page_of_block
                buffer = candidate
            else:
                if buffer:
                    parents.append((current_section, buffer_page, buffer))
                if self._count_tokens(block) > self.chunk_size:
                    for piece in self._split_by_tokens(block):
                        parents.append((current_section, page_of_block, piece))
                    buffer = ""
                    buffer_page = None
                else:
                    buffer = block
                    buffer_page = page_of_block
        if buffer:
            parents.append((current_section, buffer_page, buffer))

        chunks: list[Chunk] = []
        now = datetime.now(timezone.utc)
        for section, page, parent_text in parents:
            parent_id = str(uuid.uuid4())
            for piece_text in self._pieces(parent_text):
                child_meta = metadata.model_copy(update={
                    "chunk_id": str(uuid.uuid4()),
                    "parent_id": parent_id,
                    "section": section,
                    "page": page,
                    "created_at": now,
                    "updated_at": now,
                })
                chunks.append(Chunk(text=piece_text, metadata=child_meta))
        return chunks

    def _pieces(self, parent_text: str) -> list[str]:
        if self._count_tokens(parent_text) <= self.chunk_size:
            return [parent_text]
        return self._split_by_tokens(parent_text)


class ChunkingStrategyFactory:
    """Selects the active chunker from configuration (FR-007)."""

    _registry: dict[str, type[ChunkingStrategy]] = {
        "recursive": RecursiveTokenChunker,
    }

    @classmethod
    def register(cls, name: str, strategy: type[ChunkingStrategy]) -> None:
        cls._registry[name] = strategy

    @classmethod
    def create(cls) -> ChunkingStrategy:
        settings = get_settings()
        strategy_cls = cls._registry.get(settings.chunking_strategy)
        if strategy_cls is None:
            raise ValidationError(f"Unknown chunking strategy: {settings.chunking_strategy}")
        return strategy_cls()
