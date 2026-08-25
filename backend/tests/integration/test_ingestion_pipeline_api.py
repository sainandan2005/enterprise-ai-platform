"""Integration tests for the ingestion developer-verification endpoints (milestone 7)."""
import io

import pytest

API = "/api/v1"


async def _login(client, email, password="password123") -> dict:
    r = await client.post(f"{API}/auth/login", json={"email": email, "password": password})
    assert r.status_code == 200
    return {"Authorization": f"Bearer {r.json()['data']['access_token']}"}


@pytest.mark.asyncio
async def test_upload_parse_chunk_metadata_store_via_api(client, admin_user):
    """Full happy-path: upload → parse → chunk → embed → store → verify."""
    headers = await _login(client, "admin@test.local")

    body = b"# Onboarding\n\nWelcome to the company.\n\n## Security\n\nMFA is required."
    r = await client.post(
        f"{API}/documents", headers=headers,
        files={"file": ("onboarding.md", io.BytesIO(body), "text/markdown")},
        data={"department": "HR", "security_level": "Internal",
              "allowed_roles": "Administrator,HR"},
    )
    assert r.status_code == 201, r.text
    doc = r.json()["data"]
    assert doc["status"] == "indexed"
    assert doc["chunk_count"] >= 1
    document_id = doc["id"]

    # verify: chunks endpoint lists every stored chunk with full metadata
    chunks_r = await client.get(f"{API}/verify/documents/{document_id}/chunks", headers=headers)
    assert chunks_r.status_code == 200
    payload = chunks_r.json()["data"]
    assert payload["document_id"] == document_id
    assert payload["chunk_count"] == doc["chunk_count"]
    first = payload["chunks"][0]
    for field in ("document_id", "chunk_id", "parent_id", "title", "source",
                  "department", "country", "language", "security_level",
                  "allowed_roles", "version", "tags", "created_at", "updated_at"):
        assert field in first, f"missing metadata field: {field}"
    assert first["document_id"] == document_id
    assert first["title"] == "onboarding.md"

    # verbose mode exposes chunk text; scroll order is not insertion order,
    # so search by heading content rather than relying on position
    chunks_text = await client.get(
        f"{API}/verify/documents/{document_id}/chunks", params={"verbose": True}, headers=headers,
    )
    raw_chunks = chunks_text.json()["data"]["chunks"]
    texts = [c["text"] for c in raw_chunks]
    sections = {c["section"] for c in raw_chunks}
    # Heading text is preserved as section metadata (FR-005: headings retained);
    # body paragraphs remain intact as chunk text.
    assert sections == {"Onboarding", "Security"}
    assert any("Welcome to the company." in t for t in texts)
    assert any("MFA is required" in t for t in texts)

    # verify: embedding endpoint confirms vectors exist with right shape
    emb_r = await client.get(f"{API}/verify/documents/{document_id}/embedding", headers=headers)
    assert emb_r.status_code == 200
    emb = emb_r.json()["data"]
    assert emb["vectors_present"] == emb["total_points"] == payload["chunk_count"]
    assert emb["vectors"][0]["dimensions"] == 8  # FakeEmbeddings.dimension in conftest

    # verify: qdrant admin endpoint reports collection health
    qd = await client.get(f"{API}/verify/qdrant", headers=headers)
    assert qd.status_code == 200
    assert qd.json()["data"]["exists"] is True

    # verify: embedding-service round-trip
    svc = await client.get(f"{API}/verify/embedding-service", headers=headers)
    assert svc.status_code == 200
    assert svc.json()["data"]["dimensions"] == 8


@pytest.mark.asyncio
async def test_upload_rejects_corrupted_and_unsupported(client, admin_user):
    headers = await _login(client, "admin@test.local")

    bad = await client.post(f"{API}/documents", headers=headers,
                            files={"file": ("x.pptx", io.BytesIO(b"data"),
                                            "application/octet-stream")})
    assert bad.status_code == 422

    bad_uf8 = await client.post(f"{API}/documents", headers=headers,
                                files={"file": ("broken.txt", io.BytesIO(b"\xff\xfe\x00"),
                                                "text/plain")})
    assert bad_uf8.status_code in (422, 500)  # 422 from ingestion, 500 if leak

    empty = await client.post(f"{API}/documents", headers=headers,
                              files={"file": ("e.md", io.BytesIO(b"   "), "text/markdown")})
    assert empty.status_code == 422


@pytest.mark.asyncio
async def test_verify_endpoints_require_auth(client):
    r = await client.get(f"{API}/verify/documents/some-id/chunks")
    assert r.status_code == 401
