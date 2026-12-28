"""Integration tests: auth, document ingestion, retrieval, SQL tool (FR-050)."""
import io

import pytest

API = "/api/v1"


async def _login(client, email, password="password123") -> str:
    response = await client.post(f"{API}/auth/login",
                                 json={"email": email, "password": password})
    assert response.status_code == 200, response.text
    return response.json()["data"]["access_token"]


def _auth(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


class TestAuthFlow:
    @pytest.mark.asyncio
    async def test_login_issues_jwt(self, client, admin_user):
        token = await _login(client, "admin@test.local")
        assert token

    @pytest.mark.asyncio
    async def test_wrong_password_rejected(self, client, admin_user):
        response = await client.post(f"{API}/auth/login",
                                     json={"email": "admin@test.local", "password": "nope"})
        assert response.status_code == 401

    @pytest.mark.asyncio
    async def test_protected_endpoint_rejects_anonymous(self, client):
        response = await client.get(f"{API}/auth/me")
        assert response.status_code == 401

    @pytest.mark.asyncio
    async def test_me_returns_profile(self, client, admin_user):
        token = await _login(client, "admin@test.local")
        response = await client.get(f"{API}/auth/me", headers=_auth(token))
        assert response.json()["data"]["role"] == "Administrator"

    @pytest.mark.asyncio
    async def test_rbac_blocks_admin_endpoint_for_employee(self, client, employee_user):
        token = await _login(client, "emp@test.local")
        response = await client.get(f"{API}/admin/users", headers=_auth(token))
        assert response.status_code == 403


class TestDocumentsApi:
    @pytest.mark.asyncio
    async def test_upload_rejects_unsupported_format(self, client, admin_user):
        token = await _login(client, "admin@test.local")
        files = {"file": ("slides.pptx", io.BytesIO(b"data"), "application/octet-stream")}
        response = await client.post(f"{API}/documents", headers=_auth(token), files=files)
        assert response.status_code == 422

    @pytest.mark.asyncio
    async def test_employee_cannot_upload(self, client, employee_user):
        token = await _login(client, "emp@test.local")
        files = {"file": ("pol.txt", io.BytesIO(b"policy text"), "text/plain")}
        response = await client.post(f"{API}/documents", headers=_auth(token), files=files)
        assert response.status_code == 403

    @pytest.mark.asyncio
    async def test_upload_list_get_delete(self, client, admin_user):
        token = await _login(client, "admin@test.local")
        content = b"# Leave Policy\n\nEvery employee receives 20 annual leave days per year. " * 8
        files = {"file": ("leave.md", io.BytesIO(content), "text/markdown")}
        upload = await client.post(f"{API}/documents", headers=_auth(token), files=files,
                                   data={"security_level": "Internal",
                                         "allowed_roles": "Administrator,Employee"})
        assert upload.status_code == 201, upload.text
        document = upload.json()["data"]
        assert document["status"] == "indexed"
        assert document["chunk_count"] >= 1

        listing = await client.get(f"{API}/documents", headers=_auth(token))
        assert any(d["id"] == document["id"] for d in listing.json()["data"])

        fetched = await client.get(f"{API}/documents/{document['id']}", headers=_auth(token))
        assert fetched.status_code == 200
        assert fetched.json()["data"]["id"] == document["id"]

        deleted = await client.delete(f"{API}/documents/{document['id']}", headers=_auth(token))
        assert deleted.status_code == 200
        gone = await client.get(f"{API}/documents/{document['id']}", headers=_auth(token))
        assert gone.status_code == 404

    @pytest.mark.asyncio
    async def test_upload_always_includes_administrator(self, client, admin_user):
        token = await _login(client, "admin@test.local")
        content = b"# HR-only note\n\nThis note is scoped to HR. " * 8
        files = {"file": ("hr-note.md", io.BytesIO(content), "text/markdown")}
        upload = await client.post(f"{API}/documents", headers=_auth(token), files=files,
                                   data={"allowed_roles": "HR"})
        assert upload.status_code == 201, upload.text
        document = upload.json()["data"]
        assert set(document["allowed_roles"]) == {"HR", "Administrator"}
        listing = await client.get(f"{API}/documents", headers=_auth(token))
        assert document["id"] in {d["id"] for d in listing.json()["data"]}
        deleted = await client.delete(f"{API}/documents/{document['id']}", headers=_auth(token))
        assert deleted.status_code == 200


class TestRetrievalApi:
    @pytest.mark.asyncio
    async def test_hybrid_search_returns_authorized_chunks(self, client, admin_user):
        token = await _login(client, "admin@test.local")
        content = b"# Expense Policy\n\nTeam events are capped at $75 per person. " * 6
        files = {"file": ("expense.md", io.BytesIO(content), "text/markdown")}
        await client.post(f"{API}/documents", headers=_auth(token), files=files,
                          data={"allowed_roles": "Administrator"})

        search = await client.post(f"{API}/retrieval/search", headers=_auth(token),
                                   json={"query": "expense cap for team events"})
        assert search.status_code == 200, search.text
        payload = search.json()["data"]
        assert payload["request_id"]
        assert len(payload["chunks"]) >= 1
        assert "pipeline_trace" in payload

    @pytest.mark.asyncio
    async def test_explain_returns_pipeline_trace(self, client, admin_user):
        token = await _login(client, "admin@test.local")
        search = await client.post(f"{API}/retrieval/search", headers=_auth(token),
                                   json={"query": "anything"})
        request_id = search.json()["data"]["request_id"]
        explain = await client.get(f"{API}/retrieval/explain/{request_id}", headers=_auth(token))
        assert explain.status_code == 200
        assert explain.json()["data"]["pipeline_trace"]["strategy"] == "hybrid"


class TestSqlApi:
    @pytest.mark.asyncio
    async def test_read_only_sql_executes(self, client, admin_user):
        token = await _login(client, "admin@test.local")
        response = await client.post(f"{API}/sql/query", headers=_auth(token),
                                     json={"sql": "SELECT name FROM departments"})
        assert response.status_code == 200, response.text
        assert "columns" in response.json()["data"]

    @pytest.mark.asyncio
    async def test_write_sql_rejected(self, client, admin_user):
        token = await _login(client, "admin@test.local")
        response = await client.post(f"{API}/sql/query", headers=_auth(token),
                                     json={"sql": "DELETE FROM departments"})
        assert response.status_code == 422

    @pytest.mark.asyncio
    async def test_sql_health(self, client):
        response = await client.get(f"{API}/sql/health")
        assert response.status_code == 200
