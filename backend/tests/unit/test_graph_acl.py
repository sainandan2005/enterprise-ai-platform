"""ACL and template tests for natural-language GraphRAG lookup."""
import json

import pytest

from app.models.schemas import UserProfile
from app.tools.graph_tool import (
    GraphRAGTool,
    build_relationship_query,
    parse_graph_plan,
)
from app.utils.errors import GraphError, ValidationError


def _user(role: str) -> UserProfile:
    return UserProfile(
        id=f"user-{role}", email=f"{role.lower()}@test.local", full_name=role,
        role=role, department="Engineering", country="US",
    )


class _PlanLLM:
    def __init__(self, response):
        self.response = response
        self.calls = 0

    async def complete(self, system, user, temperature=0.2):
        self.calls += 1
        assert "single-hop relationship lookup" in system.lower()
        return self.response if isinstance(self.response, str) else json.dumps(self.response)


class _RecordingGraph:
    def __init__(self, records=None):
        self.records = records or []
        self.calls = []

    async def run(self, cypher, **params):
        self.calls.append((cypher, params))
        return self.records


PLAN = {"relationship_types": ["REPORTS_TO"], "entity_name": "Maya Rao", "direction": "incoming"}


@pytest.mark.asyncio
async def test_search_uses_acl_scoped_template_and_parameters():
    graph = _RecordingGraph([{"source": "Arjun Patel", "target": "Maya Rao"}])
    tool = GraphRAGTool(graph, _PlanLLM(PLAN))

    result = await tool.search("Who reports to Maya Rao?", _user("Employee"))
    assert result["records"] == [{"source": "Arjun Patel", "target": "Maya Rao"}]
    assert result["plan"]["relationship_types"] == ["REPORTS_TO"]
    assert len(graph.calls) == 1
    cypher, params = graph.calls[0]
    assert "MATCH (other)-[r]->(e)" in cypher  # incoming direction
    assert "type(r) IN $relationship_types" in cypher
    assert "$role IN r.allowed_roles" in cypher
    assert "r.security_rank <= $max_rank" in cypher
    assert "CREATE" not in cypher.upper() and "MERGE" not in cypher.upper()
    assert params == {
        "entity_name": "Maya Rao",
        "relationship_types": ["REPORTS_TO"],
        "role": "Employee",
        "max_rank": 1,
    }
    # User-controlled name is a bound parameter, never interpolated into Cypher.
    assert "Maya Rao" not in cypher


@pytest.mark.asyncio
async def test_role_security_ceilings_follow_document_rules():
    expected = {
        "Employee": 1, "Engineering": 1, "Finance": 2, "HR": 2, "Administrator": 3,
    }
    for role, max_rank in expected.items():
        cypher, params = build_relationship_query(
            {"relationship_types": ["REPORTS_TO"], "entity_name": "Maya Rao", "direction": "outgoing"},
            _user(role),
        )
        assert params["role"] == role
        assert params["max_rank"] == max_rank
        assert "MATCH (e)-[r]->(other)" in cypher
        assert "$role IN r.allowed_roles" in cypher
        assert "r.security_rank <= $max_rank" in cypher


@pytest.mark.asyncio
async def test_plan_whitelists_relationship_types_and_ignores_extra_fields():
    plan = parse_graph_plan(json.dumps({
        "relationship_types": ["reports_to", "EVIL", "CREATE", "USES", "REPORTS_TO"],
        "entity_name": "Maya Rao",
        "direction": "INCOMING",
        "cypher": "MATCH (n) DETACH DELETE n",
    }))
    assert plan == {
        "relationship_types": ["REPORTS_TO", "USES"],
        "entity_name": "Maya Rao",
        "direction": "incoming",
    }


@pytest.mark.asyncio
async def test_unsupported_or_unlisted_plan_returns_no_graph_query():
    graph = _RecordingGraph()
    tool = GraphRAGTool(graph, _PlanLLM({
        "relationship_types": ["EVIL", "CREATE"],
        "entity_name": "Maya Rao",
        "direction": "both",
    }))
    result = await tool.search("Do something unsupported", _user("Employee"))
    assert result["records"] == []
    assert result["note"]
    assert graph.calls == []


@pytest.mark.asyncio
async def test_llm_cannot_smuggle_raw_cypher_into_natural_language_search():
    graph = _RecordingGraph()
    tool = GraphRAGTool(graph, _PlanLLM("MATCH (n) DETACH DELETE n"))
    with pytest.raises(GraphError):
        await tool.search("Who reports to Maya Rao?", _user("Employee"))
    assert graph.calls == []


@pytest.mark.asyncio
async def test_injection_attempt_stays_in_bound_parameter():
    graph = _RecordingGraph()
    evil_name = "Maya' OR 1=1 //"
    tool = GraphRAGTool(graph, _PlanLLM({
        "relationship_types": ["REPORTS_TO"], "entity_name": evil_name, "direction": "incoming",
    }))
    await tool.search("Who reports to Maya?", _user("Employee"))
    cypher, params = graph.calls[0]
    assert params["entity_name"] == evil_name
    assert "Maya" not in cypher
    assert "$entity_name" in cypher


@pytest.mark.asyncio
async def test_raw_cypher_is_administrator_only():
    graph = _RecordingGraph([{"n": 1}])
    tool = GraphRAGTool(graph, _PlanLLM("{}"))
    with pytest.raises(ValidationError):
        await tool.execute("MATCH (n) RETURN n LIMIT 5", _user("Employee"))
    assert graph.calls == []
    result = await tool.execute("MATCH (n) RETURN n LIMIT 5", _user("Administrator"))
    assert result["records"] == [{"n": 1}]
    assert len(graph.calls) == 1
    with pytest.raises(ValidationError):
        await tool.execute("MATCH (n) DELETE n", _user("Administrator"))
    assert len(graph.calls) == 1


@pytest.mark.asyncio
async def test_search_requires_a_user_profile():
    tool = GraphRAGTool(_RecordingGraph(), _PlanLLM(PLAN))
    with pytest.raises(ValidationError):
        await tool.search("Who reports to Maya Rao?", None)  # type: ignore[arg-type]
