"""Write and delete document-derived graph facts in Neo4j.

Only :class:`GraphRAGTool` reads the graph; this module owns the write
lifecycle so ingestion can call a single method.  Every relationship in the
document-derived graph carries provenance (document, chunk, evidence,
extraction version) and ``source_document_id``; the graph starts empty because
there is no hardcoded demo graph seed.

Deletion/reindex removes only edges with that ``source_document_id``.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Sequence

from app.graph.extraction import (
    EXTRACTION_VERSION,
    RELATION_ENDPOINTS,
    DocumentExtraction,
    GraphExtractor,
    _key,
)
from app.security.authorization import SECURITY_ORDER

DELETE_DOCUMENT_EDGES_CYPHER = (
    "MATCH ()-[r]->() WHERE r.source_document_id = $document_id DELETE r"
)

# Labels/queries are built only from this fixed whitelist; user/document data
# is always passed as query parameters.
_ENTITY_QUERIES: dict[str, str] = {
    "Employee": (
        "UNWIND $rows AS row "
        "MERGE (n:Employee {name: row.name}) "
        "SET n.email = coalesce(n.email, row.email)"
    ),
    "Department": "UNWIND $rows AS row MERGE (n:Department {name: row.name})",
    "Project": "UNWIND $rows AS row MERGE (n:Project {name: row.name})",
    "Technology": "UNWIND $rows AS row MERGE (n:Technology {name: row.name})",
}


def _relationship_cypher(rel_type: str, source_label: str, target_label: str) -> str:
    if rel_type not in RELATION_ENDPOINTS:
        raise ValueError(f"Unsupported relationship type: {rel_type}")
    if (source_label, target_label) not in RELATION_ENDPOINTS[rel_type]:
        raise ValueError(f"Unsupported endpoints {source_label}->{target_label} for {rel_type}")
    return (
        "UNWIND $rows AS row "
        f"MATCH (a:{source_label} {{name: row.source}}) "
        f"MATCH (b:{target_label} {{name: row.target}}) "
        f"MERGE (a)-[r:{rel_type} {{source_document_id: row.source_document_id, "
        f"source_chunk_id: row.source_chunk_id}}]->(b) "
        "SET r.evidence = row.evidence, "
        "r.extraction_version = row.extraction_version, "
        "r.allowed_roles = row.allowed_roles, "
        "r.security_rank = row.security_rank, "
        "r.source_document_title = row.source_document_title, "
        "r.source_document_version = row.source_document_version, "
        "r.extracted_at = row.extracted_at"
    )


class GraphIngestionService:
    """Extract a document's facts and atomically-ish replace its derived edges.

    "Atomic-ish" means: extraction happens before any graph mutation. A failed
    extraction leaves the previous generation intact. Replacing runs delete
    then entity/relationship MERGEs; if a write fails mid-way, reindex the
    document to retry (same best-effort contract as the rest of the reference
    pipeline). Seed edges are never deleted.
    """

    def __init__(self, graph_client: Any, extractor: GraphExtractor, enabled: bool = True):
        self._graph = graph_client
        self._extractor = extractor
        self.enabled = bool(enabled)

    async def index_document(self, document: Any, chunks: Sequence[Any]) -> dict:
        """Extract ``document`` and replace its derived graph edges."""
        if not self.enabled:
            return {"enabled": False, "entities": 0, "relationships": 0}
        extracted = await self._extractor.extract_document(chunks)
        return await self._replace_document_graph(document, extracted)

    async def delete_document(self, document_id: str) -> None:
        """Remove all derived edges for ``document_id`` (seed edges untouched)."""
        if not self.enabled:
            return
        await self._graph.run(DELETE_DOCUMENT_EDGES_CYPHER, document_id=document_id)

    async def _replace_document_graph(
        self, document: Any, extracted: DocumentExtraction,
    ) -> dict:
        document_id = str(getattr(document, "id", ""))
        if not document_id:
            raise ValueError("document has no id; cannot write graph provenance")
        title = str(getattr(document, "title", "") or "")
        version = str(getattr(document, "version", "") or "")
        allowed_roles = list(getattr(document, "allowed_roles", []) or [])
        security_level = str(getattr(document, "security_level", "Internal") or "Internal")
        security_rank = SECURITY_ORDER.get(security_level, SECURITY_ORDER["Internal"])
        extracted_at = datetime.now(timezone.utc).isoformat()

        # Build every statement first, then write them in one transaction where
        # the driver supports it. Old derived edges are deleted only after
        # extraction succeeded; a mid-write failure rolls back to the previous
        # generation instead of leaving a partial graph.
        statements: list[tuple[str, dict]] = [
            (DELETE_DOCUMENT_EDGES_CYPHER, {"document_id": document_id}),
        ]

        entity_types: dict[str, str] = {}
        entities_by_type: dict[str, list[dict]] = {label: [] for label in _ENTITY_QUERIES}
        for entity in extracted.entities:
            if entity.type not in entities_by_type:
                continue
            name_key = _key(entity.name)
            if not name_key:
                continue
            entity_types[name_key] = entity.type
            row = {"name": entity.name}
            if entity.type == "Employee":
                row["email"] = entity.email
            entities_by_type[entity.type].append(row)
        for label, rows in entities_by_type.items():
            if rows:
                statements.append((_ENTITY_QUERIES[label], {"rows": rows}))

        rows_by_rel: dict[tuple[str, str, str], list[dict]] = {}
        seen: set[tuple[str, str, str, str]] = set()
        for rel in extracted.relationships:
            src_type = entity_types.get(_key(rel.source))
            dst_type = entity_types.get(_key(rel.target))
            if src_type is None or dst_type is None:
                continue
            endpoint = next(
                ((sl, dl) for sl, dl in RELATION_ENDPOINTS.get(rel.type, ())
                 if sl == src_type and dl == dst_type),
                None,
            )
            if endpoint is None:
                continue
            src_label, dst_label = endpoint
            identity = (rel.type, _key(rel.source), _key(rel.target), rel.chunk_id or "")
            if identity in seen:
                continue
            seen.add(identity)
            rows_by_rel.setdefault((rel.type, src_label, dst_label), []).append({
                "source": rel.source,
                "target": rel.target,
                "source_document_id": document_id,
                "source_chunk_id": rel.chunk_id or "",
                "evidence": rel.evidence,
                "extraction_version": EXTRACTION_VERSION,
                "source_document_title": title,
                "source_document_version": version,
                "extracted_at": extracted_at,
                "allowed_roles": allowed_roles,
                "security_rank": security_rank,
            })

        for (rel_type, source_label, target_label), rows in rows_by_rel.items():
            statements.append((
                _relationship_cypher(rel_type, source_label, target_label),
                {"rows": rows},
            ))

        if hasattr(self._graph, "run_transaction"):
            await self._graph.run_transaction(statements)
        else:
            # Small test doubles may implement only run(); keep the public
            # contract usable without requiring the full driver surface.
            for cypher, params in statements:
                await self._graph.run(cypher, **params)

        return {
            "enabled": True,
            "entities": sum(len(rows) for rows in entities_by_type.values()),
            "relationships": sum(len(rows) for rows in rows_by_rel.values()),
        }
