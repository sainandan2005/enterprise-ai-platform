"""End-to-end workflow tests (FR-051).

Upload document → ask question → receive cited response;
SQL routing; security filtering across roles.
"""
import io
import json

import pytest

API = "/api/v1"


async def _login(client, email, password="password123") -> dict:
    response = await client.post(f"{API}/auth/login",
                                 json={"email": email, "password": password})
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['data']['access_token']}"}


@pytest.mark.asyncio
async def test_full_rag_workflow(client, admin_user):
    """Upload → chat → cited answer → history persists."""
    headers = await _login(client, "admin@test.local")

    content = (
        "# Parental Leave Policy\n\n"
        "Parental leave is 16 weeks fully paid for the primary caregiver and "
        "6 weeks for the secondary caregiver. " * 8
    ).encode()
    upload = await client.post(
        f"{API}/documents", headers=headers,
        files={"file": ("parental-leave.md", io.BytesIO(content), "text/markdown")},
        data={"security_level": "Internal", "allowed_roles": "Administrator,Employee"},
    )
    assert upload.status_code == 201, upload.text

    chat = await client.post(f"{API}/chat", headers=headers,
                             json={"message": "How long is parental leave?"})
    assert chat.status_code == 200, chat.text
    data = chat.json()["data"]
    assert data["answer"]
    assert data["citations"], "RAG answers must carry citations"
    assert data["classification"] == "enterprise_documents"
    assert "enterprise_rag" in data["tools_used"]

    history = await client.get(f"{API}/chat/history", headers=headers)
    assert any(c["id"] == data["conversation_id"] for c in history.json()["data"])

    messages = await client.get(f"{API}/chat/history/{data['conversation_id']}", headers=headers)
    roles = [m["role"] for m in messages.json()["data"]]
    assert roles == ["user", "assistant"]


@pytest.mark.asyncio
async def test_streaming_chat(client, admin_user):
    headers = await _login(client, "admin@test.local")
    async with client.stream("POST", f"{API}/chat/stream", headers=headers,
                             json={"message": "hello"}) as response:
        assert response.status_code == 200
        body = ""
        async for chunk in response.aiter_text():
            body += chunk
    assert '"type": "meta"' in body
    assert '"type": "delta"' in body
    assert '"type": "done"' in body


@pytest.mark.asyncio
async def test_sql_routing_workflow(client, admin_user):
    """Revenue questions route to SQL, not document retrieval (FR-021)."""
    headers = await _login(client, "admin@test.local")
    chat = await client.post(f"{API}/chat", headers=headers,
                             json={"message": "What is the revenue for each department?"})
    assert chat.status_code == 200
    data = chat.json()["data"]
    assert data["classification"] == "structured_data"
    assert "sql" in data["tools_used"]
    assert "enterprise_rag" not in data["tools_used"]  # minimum tool set (FR-028)


@pytest.mark.asyncio
async def test_relationship_routing_workflow(client, admin_user):
    """Relationship questions route to GraphRAG (FR-024)."""
    headers = await _login(client, "admin@test.local")
    chat = await client.post(f"{API}/chat", headers=headers,
                             json={"message": "Who reports to Alice?"})
    data = chat.json()["data"]
    assert data["classification"] == "relationship_query"
    assert "graphrag" in data["tools_used"]


@pytest.mark.asyncio
async def test_security_filtering_hides_unauthorized_chunks(client, admin_user, employee_user):
    """Finance-only documents must never reach an Employee's context (FR-044)."""
    admin_headers = await _login(client, "admin@test.local")
    employee_headers = await _login(client, "emp@test.local")

    content = (
        "# Salary Bands\n\nSenior engineers earn between $160k and $210k base salary. " * 8
    ).encode()
    upload = await client.post(
        f"{API}/documents", headers=admin_headers,
        files={"file": ("salary-bands.md", io.BytesIO(content), "text/markdown")},
        data={"security_level": "Restricted", "allowed_roles": "Administrator,Finance"},
    )
    assert upload.status_code == 201

    employee_search = await client.post(
        f"{API}/retrieval/search", headers=employee_headers,
        json={"query": "salary bands for engineers"},
    )
    assert employee_search.status_code == 200
    assert employee_search.json()["data"]["chunks"] == [], \
        "unauthorized chunks must be excluded before context construction"

    admin_search = await client.post(
        f"{API}/retrieval/search", headers=admin_headers,
        json={"query": "salary bands for engineers"},
    )
    assert len(admin_search.json()["data"]["chunks"]) >= 1


@pytest.mark.asyncio
async def test_health_and_metrics(client):
    for path in ("health", "ready", "live"):
        response = await client.get(f"{API}/{path}")
        assert response.status_code == 200
    metrics = await client.get(f"{API}/metrics")
    assert metrics.status_code == 200
    assert "eap_http_requests_total" in metrics.text
