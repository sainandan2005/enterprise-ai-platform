"""Integration tests for reranking behavior in the pipeline (FR-017)."""
import pytest

from app.main import app as fastapi_app

API = "/api/v1"


async def _token(client, email="admin@test.local", password="password123") -> str:
    r = await client.post(f"{API}/auth/login", json={"email": email, "password": password})
    return r.json()["data"]["access_token"]


def _rebuild(settings_overrides: dict):
    import os

    for k, v in settings_overrides.items():
        os.environ[k] = v
    from app.config import get_settings
    from app.services import Container

    get_settings.cache_clear()
    fastapi_app.state.container = Container()
    get_settings.cache_clear()


class TestRerankerWiring:
    @pytest.mark.asyncio
    async def test_reranker_attached_when_enabled(self, admin_user, monkeypatch):
        monkeypatch.setenv("RERANKER_ENABLED", "true")
        _rebuild({})
        container = fastapi_app.state.container
        assert container.retrieval._reranker is not None
        assert type(container.retrieval._reranker).__name__ == "HttpCrossEncoderReranker"

    @pytest.mark.asyncio
    async def test_reranker_disabled_by_config(self, admin_user, monkeypatch):
        monkeypatch.setenv("RERANKER_ENABLED", "false")
        _rebuild({})
        container = fastapi_app.state.container
        assert container.retrieval._reranker is None
