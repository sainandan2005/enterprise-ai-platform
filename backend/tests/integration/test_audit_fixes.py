"""Tests for audit remediation items (security + standards compliance).

These are regression tests bound to specific audit findings — each test's name
references the finding it prevents from regressing.
"""
import pytest


class TestErrorEnvelope:
    """Every error path must use the spec's standard envelope (API spec §3)."""

    @pytest.mark.asyncio
    async def test_unauth_response_uses_standard_envelope(self, client):
        r = await client.get("/api/v1/auth/me")
        assert r.status_code == 401
        body = r.json()
        assert "success" in body and body.get("success") is False
        assert "error" in body and "code" in body["error"]
        assert body["error"]["code"] == "AUTHENTICATION_FAILED"

    @pytest.mark.asyncio
    async def test_forbidden_response_envelope(self, client, employee_user):
        r = await client.post("/api/v1/auth/login",
                              json={"email": "emp@test.local", "password": "password123"})
        token = r.json()["data"]["access_token"]
        resp = await client.get("/api/v1/admin/users",
                                headers={"Authorization": f"Bearer {token}"})
        assert resp.status_code == 403
        body = resp.json()
        assert body["success"] is False
        assert body["error"]["code"] == "AUTHORIZATION_FAILED"

    @pytest.mark.asyncio
    async def test_not_found_response_envelope(self, client, admin_user):
        token = await _login(client, "admin@test.local")
        r = await client.get(f"/api/v1/documents/does-not-exist",
                             headers={"Authorization": f"Bearer {token}"})
        assert r.status_code == 404
        body = r.json()
        assert body["success"] is False
        assert body["error"]["code"] == "DOCUMENT_NOT_FOUND"

    @pytest.mark.asyncio
    async def test_validation_error_uses_standard_shape(self, client, admin_user):
        token = await _login(client, "admin@test.local")
        r = await client.post("/api/v1/documents", headers={"Authorization": f"Bearer {token}"})
        assert r.status_code in (422, 400)
        assert "success" in r.json() and r.json()["success"] is False


async def _login(client, email, password="password123") -> str:
    r = await client.post("/api/v1/auth/login", json={"email": email, "password": password})
    return r.json()["data"]["access_token"]


class TestVerifyAdminOnly:
    """Verify endpoints are admin-gated (audit: chunks bypassed authorization)."""

    @pytest.mark.asyncio
    async def test_employee_cannot_verify(self, client, employee_user):
        token = await _login(client, "emp@test.local")
        r = await client.get("/api/v1/verify/documents/some-id/chunks",
                             headers={"Authorization": f"Bearer {token}"})
        assert r.status_code == 403


class TestLeastPrivilegeDefaults:
    """New documents default to uploader-role-only visibility."""

    @pytest.mark.asyncio
    async def test_upload_defaults_to_uploader_role_only(self, client, admin_user):
        import io

        token = await _login(client, "admin@test.local")
        r = await client.post(
            "/api/v1/documents",
            headers={"Authorization": f"Bearer {token}"},
            files={"file": ("policy.md", io.BytesIO(b"# Titles\n\nParagraph one."), "text/markdown")},
            # no allowed_roles passed at all
        )
        assert r.status_code == 201
        assert r.json()["data"]["allowed_roles"] == ["Administrator"]


class TestLogoutRevokesToken:
    @pytest.mark.asyncio
    async def test_token_stops_working_after_logout(self, client, admin_user):
        import asyncio

        token = await _login(client, "admin@test.local")
        headers = {"Authorization": f"Bearer {token}"}
        r1 = await client.get("/api/v1/auth/me", headers=headers)
        assert r1.status_code == 200
        await client.post("/api/v1/auth/logout", headers=headers)
        r2 = await client.get("/api/v1/auth/me", headers=headers)
        assert r2.status_code == 401
