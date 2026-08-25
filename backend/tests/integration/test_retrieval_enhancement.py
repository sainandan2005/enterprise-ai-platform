"""Integration tests for the enhanced retrieval pipeline (milestone 9)."""
import io

import pytest

from app.main import app as fastapi_app
from app.services import Container


API = "/api/v1"


def _rebuild_container() -> None:
    """Rebuild the DI container so environment toggles take effect immediately."""
    from app.config import get_settings

    get_settings.cache_clear()
    fastapi_app.state.container = Container()


async def _login(client, email, password="password123") -> dict:
    r = await client.post(f"{API}/auth/login", json={"email": email, "password": password})
    return {"Authorization": f"Bearer {r.json()['data']['access_token']}"}


@pytest.fixture
async def seeded(client, admin_user):
    headers = await _login(client, "admin@test.local")
    body = b"# Leave\n\nEvery employee gets 20 annual leave days.\n\n# Expenses\n\nTeam events capped at $75."
    await client.post(f"{API}/documents", headers=headers,
                      files={"file": ("p.md", io.BytesIO(body), "text/markdown")},
                      data={"allowed_roles": "Administrator,HR,Employee"})
    return headers


class TestEnhancementToggles:
    @pytest.mark.asyncio
    async def test_default_pipeline_no_enhancement(self, client, seeded, monkeypatch):
        for flag in ("QUERY_REWRITE_ENABLED", "QUERY_EXPANSION_ENABLED",
                     "MULTI_QUERY_ENABLED", "HYDE_ENABLED"):
            monkeypatch.setenv(flag, "false")
        _rebuild_container()
        monkeypatch.setattr(fastapi_app.state.container, "query_enhancer", None)
        fastapi_app.state.container.retrieval._enhancer = None

        r = await client.post(f"{API}/retrieval/search", headers=seeded,
                              json={"query": "leave days"})
        assert r.status_code == 200
        trace = r.json()["data"]["pipeline_trace"]
        assert trace["enhancement"] is None

    @pytest.mark.asyncio
    async def test_rewrite_and_expansion(self, client, seeded, monkeypatch):
        monkeypatch.setenv("QUERY_REWRITE_ENABLED", "true")
        monkeypatch.setenv("QUERY_EXPANSION_ENABLED", "true")
        _rebuild_container()

        r = await client.post(f"{API}/retrieval/search", headers=seeded,
                              json={"query": "leave days"})
        trace = r.json()["data"]["pipeline_trace"]
        assert trace["enhancement"] is not None
        assert "rewrite" in trace["enhancement"]["techniques"]
        assert "expansion" in trace["enhancement"]["techniques"]

    @pytest.mark.asyncio
    async def test_multi_query_merges_results(self, client, seeded, monkeypatch):
        monkeypatch.setenv("MULTI_QUERY_ENABLED", "true")
        _rebuild_container()

        r = await client.post(f"{API}/retrieval/search", headers=seeded,
                              json={"query": "leave"})
        data = r.json()["data"]
        assert data["pipeline_trace"]["enhancement"]["techniques"] == ["multi_query"]
        ids = [c["metadata"]["chunk_id"] for c in data["chunks"]]
        assert len(ids) == len(set(ids))

    @pytest.mark.asyncio
    async def test_hyde_produces_passages(self, client, seeded, monkeypatch):
        monkeypatch.setenv("HYDE_ENABLED", "true")
        _rebuild_container()

        r = await client.post(f"{API}/retrieval/search", headers=seeded,
                              json={"query": "expense cap"})
        assert "hyde" in r.json()["data"]["pipeline_trace"]["enhancement"]["techniques"]


class TestExplainEnhancementVisibility:
    @pytest.mark.asyncio
    async def test_explain_exposes_every_stage(self, client, seeded, monkeypatch):
        for flag in ("QUERY_REWRITE_ENABLED", "QUERY_EXPANSION_ENABLED",
                     "MULTI_QUERY_ENABLED", "HYDE_ENABLED"):
            monkeypatch.setenv(flag, "true")
        _rebuild_container()

        search = await client.post(f"{API}/retrieval/search", headers=seeded,
                                   json={"query": "leave policy details"})
        request_id = search.json()["data"]["request_id"]
        explain = await client.get(f"{API}/retrieval/explain/{request_id}", headers=seeded)
        data = explain.json()["data"]
        for field in ("query", "original_query", "rewritten_query",
                      "expanded_terms", "multi_queries", "hyde_passages",
                      "enhancement_techniques", "queries_executed",
                      "strategy", "candidates", "latency_ms"):
            assert field in data, f"missing: {field}"
        assert set(data["enhancement_techniques"]) == {"rewrite", "expansion", "multi_query", "hyde"}
