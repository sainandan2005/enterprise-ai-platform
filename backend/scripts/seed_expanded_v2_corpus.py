"""Seed the 28 expanded-v2 distractor documents (after seed_expanded_corpus.py).

The default 8 seed documents and the 16 v1 added documents must already be
indexed. This script adds the 28 near-duplicate distractor documents to
Postgres/Qdrant with stable IDs. Graph extraction is forced off.

    cd backend
    .venv/Scripts/python.exe scripts/seed_expanded_corpus.py
    .venv/Scripts/python.exe scripts/seed_expanded_v2_corpus.py
"""
from __future__ import annotations

import asyncio
import json
import os
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND))
os.environ["GRAPH_EXTRACTION_ENABLED"] = "false"
os.chdir(BACKEND)

from app.config import get_settings  # noqa: E402
from app.database import async_session_factory, init_db  # noqa: E402
from app.services import Container  # noqa: E402

MANIFEST = BACKEND / "tests/evaluation/expanded_v2_corpus_manifest.json"
CORPUS = BACKEND / "app/evaluation/expanded_corpus_v2"


async def main() -> None:
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    docs = [d for d in manifest["documents"] if d["source"] == "expanded_v2_distractors"]
    if len(docs) != 28:
        raise SystemExit(f"expected 28 distractor docs, found {len(docs)}")
    settings = get_settings()
    await init_db()
    container = Container()
    await container.startup()
    try:
        async with async_session_factory() as db:
            for doc in docs:
                data = (CORPUS / doc["filename"]).read_bytes()
                document = await container.ingestion.ingest(
                    db, filename=doc["filename"], data=data, title=doc["title"],
                    department=doc.get("department", "Engineering"),
                    allowed_roles=list(doc.get("allowed_roles", ["Administrator"])),
                    security_level=doc.get("security_level", "Internal"),
                    document_id=doc["document_id"],
                )
                upload_dir = Path(settings.upload_dir)
                upload_dir.mkdir(parents=True, exist_ok=True)
                (upload_dir / f"{document.id}.{document.file_type}").write_bytes(data)
                print(f"[v2] indexed {document.id} | chunks={document.chunk_count} | status={document.status}")
    finally:
        await container.shutdown()
    print("[v2] done. Total corpus should be 52 documents; run eval_expanded.py with the v2 dataset.")


if __name__ == "__main__":
    asyncio.run(main())
