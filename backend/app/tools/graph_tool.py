"""GraphRAG tool: LLM-generated, validated, read-only Cypher (FR-023, FR-024)."""
import re

from app.graph import GraphClient
from app.observability import get_logger
from app.tools.llm import LLMProvider
from app.utils.errors import GraphError, ValidationError

logger = get_logger()

FORBIDDEN = re.compile(r"\b(create|merge|delete|set|remove|drop)\b", re.IGNORECASE)

GRAPH_SCHEMA = """
Nodes: Employee(name, email), Department(name), Project(name), Technology(name)
Relationships: REPORTS_TO, MANAGES, BELONGS_TO, WORKS_ON, USES, DEPENDS_ON

Relationship provenance (properties, when present):
  source_document_id, source_chunk_id, evidence, source_document_title,
  source_document_version, extraction_version, extracted_at
Document-derived relationships carry these properties; relationships from the
built-in demo seed do not. Include the provenance columns in every RETURN when
the matched relationship has them, for example:
  RETURN a.name AS source, b.name AS target,
         r.source_document_id AS source_document_id,
         r.source_chunk_id AS source_chunk_id,
         r.evidence AS evidence
  LIMIT 25
""".strip()

CYPHER_SYSTEM_PROMPT = f"""You translate relationship questions into read-only Neo4j Cypher.

{GRAPH_SCHEMA}

Rules:
- Output ONLY raw Cypher, no markdown fences or commentary.
- MATCH ... WHERE ... RETURN ... only. Never modify the graph.
- Always LIMIT 25.
- NEVER put expressions like toLower() inside node-property maps (e.g. {{name: toLower("x")}} is invalid).
  Match case-insensitively in a WHERE clause instead: WHERE toLower(n.name) CONTAINS toLower('Bob')
- When you return a relationship, include its provenance fields when present
  (source_document_id, source_chunk_id, evidence) as extra RETURN columns.
- Do not use CREATE, MERGE, SET, DELETE, REMOVE, or DROP.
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


class GraphRAGTool:
    """Relationship-based retrieval. Document retrieval never substitutes for it."""

    def __init__(self, graph: GraphClient, llm: LLMProvider):
        self._graph = graph
        self._llm = llm

    async def search(self, question: str) -> dict:
        try:
            raw = await self._llm.complete(CYPHER_SYSTEM_PROMPT, f"Question: {question}")
            cypher = self._extract_cypher(raw)
        except Exception as exc:
            raise GraphError(f"Failed to translate question to Cypher: {exc}") from exc
        return await self.execute(cypher)

    async def execute(self, cypher: str) -> dict:
        validated = validate_cypher(cypher)
        logger.info("graph tool executing", extra={"tool": "graphrag", "extra": {"cypher": validated}})
        try:
            records = await self._graph.run(validated)
        except Exception as exc:
            raise GraphError(f"Graph query failed: {exc}") from exc
        return {"cypher": validated, "records": records}

    @staticmethod
    def _extract_cypher(raw: str) -> str:
        cleaned = raw.strip()
        if cleaned.startswith("```"):
            cleaned = re.sub(r"^```(cypher)?", "", cleaned).strip()
            cleaned = re.sub(r"```$", "", cleaned).strip()
        return cleaned


def format_graph_result(result: dict) -> str:
    lines = [f"Cypher: {result['cypher']}", ""]
    if not result["records"]:
        lines.append("No matching relationships found.")
        return "\n".join(lines)
    for record in result["records"][:25]:
        lines.append("- " + ", ".join(f"{k}: {v}" for k, v in record.items()))
    return "\n".join(lines)
