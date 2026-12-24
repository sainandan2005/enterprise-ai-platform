"""Seed the opt-in relationship-rich GraphRAG demo corpus.

Run from the backend folder against a running stack (Postgres, Qdrant, Neo4j,
embedding service, and the configured LLM endpoint):

    cd backend
    .venv/Scripts/python.exe scripts/seed_graph_demo.py

The script forces GRAPH_EXTRACTION_ENABLED=true for this process and ingests
two relationship-rich documents through the normal ingestion service. Their
derived edges carry document/chunk/evidence provenance in Neo4j. This is a
separate opt-in corpus; the default eight-document baseline corpus is not
changed. Delete the demo documents through the API/UI to remove their vectors
and derived graph edges.
"""
from __future__ import annotations

import asyncio
import os
import sys
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND_ROOT))

# Make this opt-in script self-contained even when .env leaves the flag false.
os.environ["GRAPH_EXTRACTION_ENABLED"] = "true"

from app.config import get_settings  # noqa: E402
from app.database import async_session_factory, init_db  # noqa: E402
from app.graph.demo import DEMO_DIR, document_bytes, load_gold  # noqa: E402
from app.services import Container  # noqa: E402


async def main() -> None:
    settings = get_settings()
    if not settings.graph_extraction_enabled:
        raise SystemExit("GRAPH_EXTRACTION_ENABLED did not take effect")
    gold = load_gold()
    await init_db()
    container = Container()
    await container.startup()
    try:
        async with async_session_factory() as db:
            for doc in gold["documents"]:
                data = document_bytes(doc)
                document = await container.ingestion.ingest(
                    db,
                    filename=doc["filename"],
                    data=data,
                    title=doc["title"],
                    department=doc.get("department", "Engineering"),
                    allowed_roles=list(doc.get("allowed_roles", ["Administrator"])),
                    document_id=doc["document_id"],
                )
                # Mirror the API upload path so reindex can replay the bytes.
                upload_dir = Path(settings.upload_dir)
                upload_dir.mkdir(parents=True, exist_ok=True)
                (upload_dir / f"{document.id}.{document.file_type}").write_bytes(data)
                print(f"[graph-demo] indexed {document.id} | chunks={document.chunk_count} | status={document.status}")
    finally:
        await container.shutdown()
    print("[graph-demo] done. Relationship queries can now use the extracted edges; provenance is on the edges.")


if __name__ == "__main__":
    asyncio.run(main())
