"""Shared loader for the opt-in relationship-rich GraphRAG demo corpus."""
from __future__ import annotations

import json
from pathlib import Path

from app.models.schemas import Chunk, ChunkMetadata
from app.rag.chunking import RecursiveTokenChunker

DEMO_DIR = Path(__file__).resolve().parent / "demo_docs"


def load_gold() -> dict:
    return json.loads((DEMO_DIR / "gold.json").read_text(encoding="utf-8"))


def document_bytes(document: dict) -> bytes:
    return (DEMO_DIR / document["filename"]).read_bytes()


def chunks_for_document(document: dict) -> list[Chunk]:
    """Chunk a demo document exactly as the ingestion path would (no DB/Qdrant)."""
    data = document_bytes(document)
    metadata = ChunkMetadata(
        document_id=document["document_id"],
        chunk_id="",
        title=document["title"],
        source=document["filename"],
        department=document.get("department", "Engineering"),
        security_level=document.get("security_level", "Internal"),
        allowed_roles=list(document.get("allowed_roles", ["Administrator"])),
    )
    chunker = RecursiveTokenChunker()
    return chunker.create_chunks(data.decode("utf-8"), metadata)
