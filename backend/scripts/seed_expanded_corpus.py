"""Seed the expanded evaluation corpus (24 documents total with the default 8).

Ingests the 16 additional documents listed in
``tests/evaluation/expanded_corpus_manifest.json`` (14 new topic docs + the two
relationship-rich graph demo docs) into the normal Postgres/Qdrant stack. The
default eight seed documents must already be indexed; they are not re-ingested
here. Graph extraction is forced off for this script so the expanded RAG corpus
does not alter Neo4j (use seed_graph_demo.py separately for graph QA).

    cd backend
    .venv/Scripts/python.exe scripts/seed_expanded_corpus.py
"""
from __future__ import annotations

import asyncio
import json
import os
import sys
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND_ROOT))
os.environ["GRAPH_EXTRACTION_ENABLED"] = "false"
os.chdir(BACKEND_ROOT)

from app.config import get_settings  # noqa: E402
from app.database import async_session_factory, init_db  # noqa: E402
from app.services import Container  # noqa: E402

MANIFEST = BACKEND_ROOT / "tests" / "evaluation" / "expanded_corpus_manifest.json"
CORPUS = BACKEND_ROOT / "app" / "evaluation" / "expanded_corpus"
DEMO = BACKEND_ROOT / "app" / "graph" / "demo_docs"


async def main() -> None:
    settings = get_settings()
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    await init_db()
    container = Container()
    await container.startup()
    try:
        async with async_session_factory() as db:
            for doc in manifest["documents"]:
                if doc["source"] == "default_seed":
                    continue
                folder = DEMO if doc["source"] == "graph_demo_docs" else CORPUS
                data = (folder / doc["filename"]).read_bytes()
                document = await container.ingestion.ingest(
                    db,
                    filename=doc["filename"],
                    data=data,
                    title=doc["title"],
                    department=doc.get("department", "Engineering"),
                    allowed_roles=list(doc.get("allowed_roles", ["Administrator"])),
                    security_level=doc.get("security_level", "Internal"),
                    document_id=doc["document_id"],
                )
                upload_dir = Path(settings.upload_dir)
                upload_dir.mkdir(parents=True, exist_ok=True)
                (upload_dir / f"{document.id}.{document.file_type}").write_bytes(data)
                print(f"[expanded] indexed {document.id} | chunks={document.chunk_count} | status={document.status}")
    finally:
        await container.shutdown()
    print("[expanded] done. Total corpus should be 24 documents; run eval_expanded.py next.")


if __name__ == "__main__":
    asyncio.run(main())
