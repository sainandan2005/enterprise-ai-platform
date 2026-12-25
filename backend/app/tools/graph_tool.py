"""GraphRAG tool: ACL-scoped relationship lookup via validated query templates.

Natural-language relationship questions no longer execute LLM-written Cypher.
The LLM plans a single-hop lookup (allowed relationship types + entity name +
direction); the backend builds a fixed, parameterised Cypher template that
always applies the caller's document ACL predicates. Raw Cypher remains
Administrator-only through ``execute()``.

Why templates: an LLM-generated MATCH can omit an ACL predicate or use an
aggregate, and post-filtering rows in Python would leak through counts/LIMIT.
The template is the security boundary.
"""
from __future__ import annotations

import json
import re
from typing import Any

from app.graph import GraphClient
from app.graph.extraction import RELATION_ENDPOINTS
from app.models.schemas import UserProfile
from app.observability import get_logger
from app.security.authorization import MAX_LEVEL_BY_ROLE
from app.tools.llm import LLMProvider
from app.utils.errors import GraphError, ValidationError

logger = get_logger()

FORBIDDEN = re.compile(r"\b(create|merge|delete|set|remove|drop)\b", re.IGNORECASE)

ALLOWED_RELATIONSHIP_TYPES: tuple[str, ...] = tuple(RELATION_ENDPOINTS)
ENTITY_LABELS: tuple[str, ...] = ("Employee", "Department", "Project", "Technology")

GRAPH_SCHEMA = """
Nodes: Employee(name, email), Department(name), Project(name), Technology(name)
Relationships: REPORTS_TO, MANAGES, BELONGS_TO, WORKS_ON, USES, DEPENDS_ON
Every relationship is document-derived and carries ACL properties:
  allowed_roles (list), security_rank (int), source_document_id,
  source_chunk_id, evidence, source_document_title, source_document_version,
  extraction_version, extracted_at
""".strip()

# Kept for callers that still reference the old prompt constant (e.g. raw
# Cypher admin tools); natural-language search uses GRAPH_PLAN_PROMPT instead.
CYPHER_SYSTEM_PROMPT = """You translate relationship questions into read-only Neo4j Cypher.

%s

Rules:
- Output ONLY raw Cypher, no markdown fences or commentary.
- MATCH ... WHERE ... RETURN ... only. Never modify the graph.
- Always LIMIT 25.
- Do not use CREATE, MERGE, SET, DELETE, REMOVE, or DROP.
""" % GRAPH_SCHEMA

GRAPH_PLAN_PROMPT = """You plan a single-hop relationship lookup on a document-derived enterprise graph.

Graph vocabulary:
- Employee, Department, Project, Technology (nodes)
- REPORTS_TO (Employee -> Employee)
- MANAGES (Employee -> Department or Project)
- BELONGS_TO (Employee -> Department)
- WORKS_ON (Employee -> Project)
- USES (Project -> Technology)
- DEPENDS_ON (Project -> Technology)

Return ONLY strict JSON in this exact shape:
{"relationship_types": ["REPORTS_TO"], "entity_name": "Maya Rao", "direction": "incoming"}

Rules:
1. `relationship_types` is a non-empty list drawn only from the six relationship types above, or an empty list if the question cannot be answered by a single-hop relationship lookup among direct neighbours of one named entity.
2. `entity_name` must be a person, department, project, or technology explicitly named in the question. Never invent a name or use a generic placeholder.
3. `direction` is one of:
   - "incoming": the named entity is the TARGET (e.g. "Who reports to Maya Rao?" -> REPORTS_TO, incoming; "Who manages the Customer Insights project?" -> MANAGES, incoming)
   - "outgoing": the named entity is the SOURCE (e.g. "Which projects does Sofia Martinez work on?" -> WORKS_ON, outgoing; "Which department does Priya Shah belong to?" -> BELONGS_TO, outgoing)
   - "both": the question asks for relationships around the entity without a clear direction.
4. If the question requires multiple hops, counting, comparison, or an entity not explicitly named, return {"relationship_types": [], "entity_name": null, "direction": "both"}.
5. Include every relationship type needed by the question (for example "uses or depends on" may need ["USES", "DEPENDS_ON"]).
6. Return JSON only: no markdown, no commentary, no explanation.
"""


def validate_cypher(cypher: str) -> str:
    cleaned = cypher.strip().rstrip(";")
    if not cleaned:
        raise ValidationError("Empty Cypher statement")
    lowered = cleaned.lower()
    if not lowered.startswith(("match", "with", "return")):
        raise ValidationError("Only read-only MATCH queries are permitted")
    if FORBIDDEN.search(lowered):
        raise ValidationError("Write operations are not permitted on the knowledge graph")
    return cleaned


def parse_graph_plan(raw: str) -> dict:
    """Parse and whitelist the LLM's single-hop lookup plan."""
    text = (raw or "").strip()
    if not text:
        raise GraphError("Empty graph lookup plan")
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text, flags=re.IGNORECASE)
        text = re.sub(r"\s*```$", "", text)
    try:
        payload = json.loads(text)
    except json.JSONDecodeError:
        start, end = text.find("{"), text.rfind("}")
        if start < 0 or end <= start:
            raise GraphError("Graph lookup plan is not JSON") from None
        try:
            payload = json.loads(text[start:end + 1])
        except json.JSONDecodeError as exc:
            raise GraphError(f"Graph lookup plan is not valid JSON: {exc}") from exc
    if not isinstance(payload, dict):
        raise GraphError("Graph lookup plan must be a JSON object")

    raw_types = payload.get("relationship_types") or []
    if isinstance(raw_types, str):
        raw_types = [raw_types]
    types: list[str] = []
    if isinstance(raw_types, list):
        for item in raw_types:
            rel_type = str(item).strip().upper()
            if rel_type in ALLOWED_RELATIONSHIP_TYPES and rel_type not in types:
                types.append(rel_type)

    raw_name = payload.get("entity_name")
    entity_name = str(raw_name).strip() if isinstance(raw_name, str) else ""
    if len(entity_name) > 160:
        entity_name = entity_name[:160].strip()
    direction = str(payload.get("direction") or "both").strip().lower()
    if direction not in ("incoming", "outgoing", "both"):
        direction = "both"
    return {
        "relationship_types": types,
        "entity_name": entity_name or None,
        "direction": direction,
    }


def build_relationship_query(plan: dict, user: UserProfile) -> tuple[str, dict]:
    """Build the fixed ACL-scoped Cypher template for a validated plan.

    Only plan values from the whitelist feed identifiers/relationship types;
    the entity name, role, and max security rank are bound as parameters.
    """
    rel_types = [t for t in plan.get("relationship_types", []) if t in ALLOWED_RELATIONSHIP_TYPES]
    entity_name = plan.get("entity_name")
    if not rel_types or not entity_name:
        raise ValidationError("Graph lookup plan is empty")
    direction = plan.get("direction", "both")
    labels = " OR ".join(f"e:{label}" for label in ENTITY_LABELS)
    if direction == "incoming":
        edge_pattern = "MATCH (other)-[r]->(e)"
    elif direction == "outgoing":
        edge_pattern = "MATCH (e)-[r]->(other)"
    else:
        edge_pattern = "MATCH (e)-[r]-(other)"
    cypher = (
        f"MATCH (e) WHERE ({labels}) AND toLower(e.name) CONTAINS toLower($entity_name) "
        f"{edge_pattern} "
        "WHERE type(r) IN $relationship_types "
        "AND $role IN r.allowed_roles AND r.security_rank <= $max_rank "
        "RETURN e.name AS matched_entity, startNode(r).name AS source, "
        "type(r) AS relationship, endNode(r).name AS target, "
        "r.source_document_id AS source_document_id, "
        "r.source_chunk_id AS source_chunk_id, r.evidence AS evidence, "
        "r.source_document_title AS source_document_title, "
        "r.source_document_version AS source_document_version, "
        "r.extraction_version AS extraction_version, r.extracted_at AS extracted_at "
        "LIMIT 25"
    )
    max_rank = MAX_LEVEL_BY_ROLE.get(user.role, MAX_LEVEL_BY_ROLE["Employee"])
    params = {
        "entity_name": entity_name,
        "relationship_types": rel_types,
        "role": user.role,
        "max_rank": max_rank,
    }
    return cypher, params


class GraphRAGTool:
    """Relationship-based retrieval through ACL-scoped templates."""

    def __init__(self, graph: GraphClient, llm: LLMProvider):
        self._graph = graph
        self._llm = llm

    async def search(self, question: str, user: UserProfile) -> dict:
        """Plan a single-hop lookup, then execute the ACL-scoped template.

        The LLM never supplies Cypher here: it only selects an allowed
        relationship type (or types), a named entity, and a direction.
        """
        if user is None:
            raise ValidationError("Graph lookup requires an authenticated user profile")
        try:
            raw = await self._llm.complete(GRAPH_PLAN_PROMPT, f"Question: {question}")
        except Exception as exc:
            raise GraphError(f"Failed to plan graph lookup: {exc}") from exc
        plan = parse_graph_plan(raw)
        if not plan["relationship_types"] or not plan["entity_name"]:
            return {
                "cypher": "",
                "records": [],
                "plan": plan,
                "note": "No supported single-hop relationship lookup for this question.",
            }
        cypher, params = build_relationship_query(plan, user)
        logger.info("graph tool executing", extra={
            "tool": "graphrag",
            "extra": {"relationship_types": plan["relationship_types"],
                      "direction": plan["direction"], "role": user.role},
        })
        try:
            records = await self._graph.run(cypher, **params)
        except Exception as exc:
            raise GraphError(f"Graph query failed: {exc}") from exc
        return {"cypher": cypher, "records": records, "plan": plan}

    async def execute(self, cypher: str, user: UserProfile) -> dict:
        """Execute Administrator-only raw Cypher (the break-glass path)."""
        if user is None or user.role != "Administrator":
            raise ValidationError("Raw Cypher requires the Administrator role")
        validated = validate_cypher(cypher)
        logger.info("graph tool executing raw cypher", extra={
            "tool": "graphrag", "extra": {"role": user.role},
        })
        try:
            records = await self._graph.run(validated)
        except Exception as exc:
            raise GraphError(f"Graph query failed: {exc}") from exc
        return {"cypher": validated, "records": records}

    @staticmethod
    def _extract_cypher(raw: str) -> str:
        """Kept for backwards compatibility with administrator-only callers."""
        cleaned = raw.strip()
        if cleaned.startswith("```"):
            cleaned = re.sub(r"^```(cypher)?", "", cleaned).strip()
            cleaned = re.sub(r"```$", "", cleaned).strip()
        return cleaned


def format_graph_result(result: dict) -> str:
    if result.get("note"):
        return str(result["note"])
    lines = [f"Cypher: {result.get('cypher', '')}", ""]
    records = result.get("records", [])
    if not records:
        lines.append("No matching relationships found.")
        return "\n".join(lines)
    for record in records[:25]:
        lines.append("- " + ", ".join(f"{k}: {v}" for k, v in record.items()))
    return "\n".join(lines)
