"""Real-infrastructure integration tests (strengthens FR-050 coverage).

These exercise the actual services — PostgreSQL, Qdrant, Neo4j, embedding and
reranker — rather than in-memory fakes. Marked `@pytest.mark.live` and skipped
by default. Run with:

    pytest -m live --no-cov  # or: pytest -m "live"

They assume `docker compose up -d` has been run and all healthchecks pass.
"""
import pytest

LIVE_MARKER = pytest.mark.live


@LIVE_MARKER
@pytest.mark.asyncio
async def test_live_postgres_health():
    import asyncpg

    conn = await asyncpg.connect(host="localhost", port=5433, user="eap",
                                 password="eap", database="eap")
    value = await conn.fetchval("SELECT 1")
    await conn.close()
    assert value == 1


@LIVE_MARKER
@pytest.mark.asyncio
async def test_live_qdrant_collection():
    from qdrant_client import AsyncQdrantClient

    client = AsyncQdrantClient(host="localhost", port=6333)
    collections = await client.get_collections()
    names = [c.name for c in collections.collections]
    assert "enterprise-documents" in names


@LIVE_MARKER
@pytest.mark.asyncio
async def test_live_neo4j_answers_relationships():
    from app.graph import GraphClient

    client = GraphClient()
    records = await client.run(
        "MATCH (p:Project {name: 'RAG Platform'})<-[:MANAGES]-(e:Employee) "
        "RETURN e.name AS manager"
    )
    await client.close()
    assert any("Alice Chen" in r.get("manager", "") for r in records)


@LIVE_MARKER
@pytest.mark.asyncio
async def test_live_embedding_service_round_trip():
    import httpx

    async with httpx.AsyncClient(timeout=30.0) as http:
        response = await http.post(
            "http://localhost:8001/embed", json={"texts": ["auditing our platform".capitalize()]}
        )
        assert response.status_code == 200
        data = response.json()
    assert data.get("model") and len(data.get("vectors", data.get("embeddings", []))) == 1


@LIVE_MARKER
@pytest.mark.asyncio
async def test_live_reranker_service_round_trip():
    import httpx

    async with httpx.AsyncClient(timeout=60.0) as http:
        response = await http.post(
            "http://localhost:8002/rerank",
            json={
                "query": "labour laws",
                "candidates": [
                    "Employees receive 20 annual leave days.",
                    "The capital of France is Paris.",
                ],
            },
        )
        assert response.status_code == 200
        scored = response.json().get("ranked_results", response.json().get("results"))
        assert len(scored) == 2
        assert scored[0]["index"] == 0  # leave-policy chunk outranks Paris
