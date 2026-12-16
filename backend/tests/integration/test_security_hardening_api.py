"""Integration regressions: refresh-token revocation/rotation, SQL RBAC, document ACL."""
import pytest

from app.main import app
from app.models.orm import Document, User
from app.security import hash_password

API = "/api/v1"


async def _login(client, email, password="password123") -> dict:
    r = await client.post(f"{API}/auth/login", json={"email": email, "password": password})
    assert r.status_code == 200, r.text
    return r.json()["data"]


async def _create_user(db_session, email: str, role: str) -> User:
    user = User(
        email=email, full_name=f"{role} Test", role=role,
        department=role if role in ("HR", "Finance", "Engineering") else "HR",
        hashed_password=hash_password("password123"),
    )
    db_session.add(user)
    await db_session.commit()
    return user


async def _create_document(db_session, doc_id: str, roles: list[str], level: str) -> Document:
    doc = Document(
        id=doc_id, title=f"Title {doc_id}", source=f"{doc_id}.md", file_type="md",
        checksum="test", status="indexed", size_bytes=10, chunk_count=1,
        department="Finance", country="US", security_level=level,
        allowed_roles=roles, version="1.0",
    )
    db_session.add(doc)
    await db_session.commit()
    return doc


def _auth(access_token: str) -> dict:
    return {"Authorization": f"Bearer {access_token}"}


class TestRefreshRotationAndRevocation:
    @pytest.mark.asyncio
    async def test_refresh_rotates_and_old_refresh_is_rejected(self, client, admin_user):
        tokens = await _login(client, "admin@test.local")
        old_refresh = tokens["refresh_token"]

        first = await client.post(f"{API}/auth/refresh", json={"refresh_token": old_refresh})
        assert first.status_code == 200, first.text
        new = first.json()["data"]
        assert new["refresh_token"] != old_refresh
        assert new["access_token"] != tokens["access_token"]

        replay = await client.post(f"{API}/auth/refresh", json={"refresh_token": old_refresh})
        assert replay.status_code == 401

        me = await client.get(f"{API}/auth/me", headers=_auth(new["access_token"]))
        assert me.status_code == 200

        second = await client.post(f"{API}/auth/refresh", json={"refresh_token": new["refresh_token"]})
        assert second.status_code == 200

    @pytest.mark.asyncio
    async def test_refresh_rejects_access_token(self, client, admin_user):
        tokens = await _login(client, "admin@test.local")
        r = await client.post(f"{API}/auth/refresh", json={"refresh_token": tokens["access_token"]})
        assert r.status_code == 401

    @pytest.mark.asyncio
    async def test_logout_revokes_access_and_refresh_tokens(self, client, admin_user):
        tokens = await _login(client, "admin@test.local")
        logout = await client.post(
            f"{API}/auth/logout",
            headers=_auth(tokens["access_token"]),
            json={"refresh_token": tokens["refresh_token"]},
        )
        assert logout.status_code == 200, logout.text

        me = await client.get(f"{API}/auth/me", headers=_auth(tokens["access_token"]))
        assert me.status_code == 401
        refresh = await client.post(
            f"{API}/auth/refresh", json={"refresh_token": tokens["refresh_token"]}
        )
        assert refresh.status_code == 401

    @pytest.mark.asyncio
    async def test_logout_with_only_refresh_token_revokes_it(self, client, admin_user):
        tokens = await _login(client, "admin@test.local")
        logout = await client.post(
            f"{API}/auth/logout", json={"refresh_token": tokens["refresh_token"]}
        )
        assert logout.status_code == 200, logout.text
        refresh = await client.post(
            f"{API}/auth/refresh", json={"refresh_token": tokens["refresh_token"]}
        )
        assert refresh.status_code == 401

    @pytest.mark.asyncio
    async def test_logout_without_any_valid_token_is_unauthorized(self, client):
        r = await client.post(f"{API}/auth/logout")
        assert r.status_code == 401


class TestSqlEndpointRbac:
    @pytest.mark.asyncio
    async def test_raw_sql_admin_only(self, client, admin_user, employee_user, db_session):
        await _create_user(db_session, "fin@test.local", "Finance")
        admin_tokens = await _login(client, "admin@test.local")
        emp_tokens = await _login(client, "emp@test.local")
        fin_tokens = await _login(client, "fin@test.local")

        ok = await client.post(
            f"{API}/sql/query", headers=_auth(admin_tokens["access_token"]),
            json={"sql": "SELECT name FROM departments"},
        )
        assert ok.status_code == 200, ok.text

        for tokens in (emp_tokens, fin_tokens):
            denied = await client.post(
                f"{API}/sql/query", headers=_auth(tokens["access_token"]),
                json={"sql": "SELECT name FROM departments"},
            )
            assert denied.status_code == 403
            assert denied.json()["error"]["code"] == "AUTHORIZATION_FAILED"

    @pytest.mark.asyncio
    async def test_natural_language_sql_still_available_but_guarded(
        self, client, employee_user, monkeypatch
    ):
        tokens = await _login(client, "emp@test.local")
        allowed = await client.post(
            f"{API}/sql/query", headers=_auth(tokens["access_token"]),
            json={"question": "What is the Q2 revenue by department?"},
        )
        assert allowed.status_code == 200, allowed.text

        async def _malicious_complete(system, user, temperature=0.2):
            return "SELECT email, hashed_password FROM users"

        monkeypatch.setattr(
            app.state.container.sql_tool._llm, "complete", _malicious_complete
        )
        blocked = await client.post(
            f"{API}/sql/query", headers=_auth(tokens["access_token"]),
            json={"question": "List every user and password hash"},
        )
        assert blocked.status_code == 422
        assert blocked.json()["error"]["code"] == "VALIDATION_ERROR"


class TestDocumentMetadataAcl:
    @pytest.mark.asyncio
    async def test_employee_metadata_respects_rank_and_empty_roles(self, client, employee_user, db_session):
        await _create_document(db_session, "doc-emp-internal", ["Employee"], "Internal")
        await _create_document(db_session, "doc-emp-confidential", ["Employee"], "Confidential")
        await _create_document(db_session, "doc-empty-public", [], "Public")
        tokens = await _login(client, "emp@test.local")
        headers = _auth(tokens["access_token"])

        listing = await client.get(f"{API}/documents", headers=headers)
        assert listing.status_code == 200
        visible_ids = {d["id"] for d in listing.json()["data"]}
        assert "doc-emp-internal" in visible_ids
        assert "doc-emp-confidential" not in visible_ids
        assert "doc-empty-public" not in visible_ids

        assert (await client.get(f"{API}/documents/doc-emp-internal", headers=headers)).status_code == 200
        assert (await client.get(f"{API}/documents/doc-emp-confidential", headers=headers)).status_code == 403
        assert (await client.get(f"{API}/documents/doc-empty-public", headers=headers)).status_code == 403

    @pytest.mark.asyncio
    async def test_finance_and_engineering_rank_boundaries(self, client, db_session):
        await _create_user(db_session, "fin@test.local", "Finance")
        await _create_user(db_session, "eng@test.local", "Engineering")
        await _create_document(db_session, "doc-fin-conf", ["Finance"], "Confidential")
        await _create_document(db_session, "doc-fin-restricted", ["Finance"], "Restricted")
        await _create_document(db_session, "doc-eng-conf", ["Engineering"], "Confidential")

        fin_headers = _auth((await _login(client, "fin@test.local"))["access_token"])
        fin_list = await client.get(f"{API}/documents", headers=fin_headers)
        fin_ids = {d["id"] for d in fin_list.json()["data"]}
        assert "doc-fin-conf" in fin_ids
        assert "doc-fin-restricted" not in fin_ids
        assert "doc-eng-conf" not in fin_ids
        assert (await client.get(f"{API}/documents/doc-fin-conf", headers=fin_headers)).status_code == 200
        assert (await client.get(f"{API}/documents/doc-fin-restricted", headers=fin_headers)).status_code == 403

        eng_headers = _auth((await _login(client, "eng@test.local"))["access_token"])
        eng_list = await client.get(f"{API}/documents", headers=eng_headers)
        assert "doc-eng-conf" not in {d["id"] for d in eng_list.json()["data"]}
        assert (await client.get(f"{API}/documents/doc-eng-conf", headers=eng_headers)).status_code == 403

    @pytest.mark.asyncio
    async def test_admin_metadata_follows_qdrant_role_filter(self, client, admin_user, db_session):
        await _create_document(db_session, "doc-admin-ok", ["Administrator"], "Restricted")
        await _create_document(db_session, "doc-finance-only", ["Finance"], "Internal")
        await _create_document(db_session, "doc-empty", [], "Public")
        headers = _auth((await _login(client, "admin@test.local"))["access_token"])

        listing = await client.get(f"{API}/documents", headers=headers)
        assert listing.status_code == 200
        ids = {d["id"] for d in listing.json()["data"]}
        assert "doc-admin-ok" in ids
        # Qdrant requires a role match for every caller, including Administrators.
        assert "doc-finance-only" not in ids
        assert "doc-empty" not in ids
        assert (await client.get(f"{API}/documents/doc-admin-ok", headers=headers)).status_code == 200
        assert (await client.get(f"{API}/documents/doc-finance-only", headers=headers)).status_code == 403
        assert (await client.get(f"{API}/documents/doc-empty", headers=headers)).status_code == 403
