"""Integration tests for the retrieval API (FR-013..FR-016, milestone 9).

Verifies vector/hybrid search, metadata filtering, RBAC-scoped results, and
the explain endpoint end-to-end through FastAPI.
"""
import io

import pytest

API = "/api/v1"


async def _login(client, email, password="password123") -> dict:
    r = await client.post(f"{API}/auth/login", json={"email": email, "password": password})
    assert r.status_code == 200
    return {"Authorization": f"Bearer {r.json()['data']['access_token']}"}


@pytest.fixture
async def seeded_docs(client, admin_user):
    """Two documents across departments so filters have signal."""
    headers = await _login(client, "admin@test.local")
    docs = {}
    for title, dept, content, roles in [
        ("HR Policy", "HR", b"# Remote Work\n\nTwo days per week remote allowed.", "Administrator,HR,Employee"),
        ("Finance Controls", "Finance", b"# Invoice Controls\n\nNet 30 payment terms apply.", "Administrator,Finance"),
    ]:
        r = await client.post(
            f"{API}/documents", headers=headers,
            files={"file": (f"{title.replace(' ', '_')}.md", io.BytesIO(content), "text/markdown")},
            data={"department": dept, "security_level": "Internal", "allowed_roles": roles},
        )
        assert r.status_code == 201
        docs[title] = r.json()["data"]["id"]
    docs["_headers"] = headers
    return docs


class TestVectorVsHybrid:
    @pytest.mark.asyncio
    async def test_strategy_override(self, client, admin_user, seeded_docs):
        headers = seeded_docs["_headers"]
        for strategy in ("vector", "hybrid"):
            r = await client.post(f"{API}/retrieval/search", headers=headers,
                                  json={"query": "remote work days", "strategy": strategy})
            assert r.status_code == 200
            data = r.json()["data"]
            assert data["pipeline_trace"]["strategy"] == strategy
            assert len(data["chunks"]) >= 1

    @pytest.mark.asyncio
    async def test_default_is_hybrid(self, client, admin_user, seeded_docs):
        headers = seeded_docs["_headers"]
        r = await client.post(f"{API}/retrieval/search", headers=headers,
                              json={"query": "invoice payment"})
        assert r.json()["data"]["pipeline_trace"]["strategy"] == "hybrid"


class TestMetadataFilters:
    @pytest.mark.asyncio
    async def test_department_filter(self, client, admin_user, seeded_docs):
        headers = seeded_docs["_headers"]
        r = await client.post(f"{API}/retrieval/search", headers=headers,
                              json={"query": "remote work", "filters": {"department": "HR"}})
        data = r.json()["data"]
        assert all(c["metadata"]["department"] == "HR" for c in data["chunks"])
        assert data["pipeline_trace"]["filters"]["department"] == "HR"

    @pytest.mark.asyncio
    async def test_document_id_filter(self, client, admin_user, seeded_docs):
        headers = seeded_docs["_headers"]
        hr_id = seeded_docs["HR Policy"]
        r = await client.post(f"{API}/retrieval/search", headers=headers,
                              json={"query": "remote work", "filters": {"document_id": hr_id}})
        data = r.json()["data"]
        assert all(c["metadata"]["document_id"] == hr_id for c in data["chunks"])

    @pytest.mark.asyncio
    async def test_role_filtering_is_enforced(self, client, employee_user, seeded_docs):
        # Employee must not see Finance chunks — even if the department filter is Finance.
        emp_headers = await _login(client, "emp@test.local")
        r = await client.post(f"{API}/retrieval/search", headers=emp_headers,
                              json={"query": "invoice payment", "filters": {"department": "Finance"}})
        data = r.json()["data"]
        assert all(c["metadata"]["department"] != "Finance" for c in data["chunks"])


class TestExplainEndpoint:
    @pytest.mark.asyncio
    async def test_explain_returns_full_debug_payload(self, client, admin_user, seeded_docs):
        headers = seeded_docs["_headers"]
        r = await client.post(f"{API}/retrieval/search", headers=headers,
                              json={"query": "remote work policy", "strategy": "hybrid"})
        request_id = r.json()["data"]["request_id"]
        explain = await client.get(f"{API}/retrieval/explain/{request_id}", headers=headers)
        assert explain.status_code == 200
        data = explain.json()["data"]
        for field in ("request_id", "query", "classification", "strategy",
                      "metadata_filters", "embedding_model", "latency_ms", "candidates"):
            assert field in data, f"missing: {field}"
        assert data["strategy"] == "hybrid"
        assert data["embedding_model"]  # provider name recorded
        assert isinstance(data["latency_ms"], int)
        assert data["candidates"] and data["candidates"][0]["score"] >= 0

    @pytest.mark.asyncio
    async def test_explain_unknown_request_id_returns_404(self, client, admin_user):
        headers = await _login(client, "admin@test.local")
        r = await client.get(f"{API}/retrieval/explain/does-not-exist", headers=headers)
        assert r.status_code == 404


class TestParentChild:
    @pytest.mark.asyncio
    async def test_parent_ids_exposed(self, client, admin_user, seeded_docs):
        headers = seeded_docs["_headers"]
        r = await client.post(f"{API}/retrieval/search", headers=headers,
                              json={"query": "remote work"})
        data = r.json()["data"]
        chunk_with_parent = next(c for c in data["chunks"] if c["metadata"]["parent_id"])
        # When parent expansion is enabled, parent text gets pulled from the store.
        assert chunk_with_parent["metadata"]["parent_id"]
        assert isinstance(data["chunks"][0]["metadata"]["document_id"], str)
