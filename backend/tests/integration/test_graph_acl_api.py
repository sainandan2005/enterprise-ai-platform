"""API-level GraphRAG ACL tests (template scoping + admin-only raw Cypher)."""
import pytest

API = "/api/v1"


async def _login(client, email, password="password123") -> dict:
    r = await client.post(f"{API}/auth/login", json={"email": email, "password": password})
    assert r.status_code == 200
    return {"Authorization": f"Bearer {r.json()['data']['access_token']}"}


class _RecordingGraph:
    def __init__(self):
        self.calls = []

    async def run(self, cypher, **params):
        self.calls.append((cypher, params))
        return [{"source": "Bob Kumar", "relationship": "REPORTS_TO", "target": "Alice Chen"}]


@pytest.mark.asyncio
async def test_natural_language_graph_search_is_acl_scoped_by_role(client, admin_user, employee_user):
    from app.main import app

    container = app.state.container
    recorder = _RecordingGraph()
    old_graph = container.graph_tool._graph
    container.graph_tool._graph = recorder
    try:
        employee = await _login(client, "emp@test.local")
        r = await client.post(f"{API}/graph/search", headers=employee,
                              json={"query": "Who reports to Alice?"})
        assert r.status_code == 200, r.text
        assert r.json()["data"]["records"] == [
            {"source": "Bob Kumar", "relationship": "REPORTS_TO", "target": "Alice Chen"}
        ]
        assert len(recorder.calls) == 1
        cypher, params = recorder.calls[0]
        assert "$role IN r.allowed_roles" in cypher
        assert "r.security_rank <= $max_rank" in cypher
        assert params["role"] == "Employee"
        assert params["max_rank"] == 1
    finally:
        container.graph_tool._graph = old_graph


@pytest.mark.asyncio
async def test_raw_cypher_stays_administrator_only(client, admin_user, employee_user):
    from app.main import app

    container = app.state.container
    recorder = _RecordingGraph()
    old_graph = container.graph_tool._graph
    container.graph_tool._graph = recorder
    try:
        employee = await _login(client, "emp@test.local")
        blocked = await client.post(f"{API}/graph/search", headers=employee,
                                    json={"query": "raw", "echo_cypher": "MATCH (n) RETURN n LIMIT 5"})
        assert blocked.status_code == 403
        assert recorder.calls == []

        admin = await _login(client, "admin@test.local")
        allowed = await client.post(f"{API}/graph/search", headers=admin,
                                    json={"query": "raw", "echo_cypher": "MATCH (n) RETURN n LIMIT 5"})
        assert allowed.status_code == 200, allowed.text
        assert len(recorder.calls) == 1
    finally:
        container.graph_tool._graph = old_graph
