"""Unit tests for document-driven graph extraction and provenance writes."""
import json
from types import SimpleNamespace

import pytest

from app.graph.extraction import (
    DocumentExtraction,
    ExtractedEntity,
    ExtractedRelationship,
    GraphExtractionError,
    GraphExtractor,
    parse_extraction,
)
from app.graph.ingestion import DELETE_DOCUMENT_EDGES_CYPHER, GraphIngestionService
from app.models.schemas import Chunk, ChunkMetadata
from app.rag.ingestion import IngestionService

TEXT = (
    "Maya Rao manages the Data Engineering department. "
    "Maya Rao manages the Data Platform project. "
    "Arjun Patel belongs to the Data Engineering department. "
    "Arjun Patel reports to Maya Rao. "
    "Arjun Patel works on the Data Platform project. "
    "The Data Platform project uses PostgreSQL. "
    "The Data Platform project depends on PostgreSQL."
)


def _chunk(text=TEXT, chunk_id="chunk-1", title="Org", section="Team"):
    return Chunk(
        text=text,
        metadata=ChunkMetadata(
            document_id="doc-1", chunk_id=chunk_id, title=title, source="org.md",
            section=section, page=1, department="Data Engineering",
            allowed_roles=["Administrator", "Engineering"],
        ),
    )


def _payload():
    return {
        "entities": [
            {"type": "Employee", "name": "Maya Rao"},
            {"type": "Employee", "name": "Arjun Patel"},
            {"type": "Project", "name": "Data Platform"},
            {"type": "Department", "name": "Data Engineering"},
            {"type": "Technology", "name": "PostgreSQL"},
            {"type": "Employee", "name": "Ghost Person"},
        ],
        "relationships": [
            {"type": "MANAGES", "source": "Maya Rao", "target": "Data Engineering",
             "evidence": "Maya Rao manages the Data Engineering department."},
            {"type": "MANAGES", "source": "Maya Rao", "target": "Data Platform",
             "evidence": "Maya Rao manages the Data Platform project."},
            {"type": "BELONGS_TO", "source": "Arjun Patel", "target": "Data Engineering",
             "evidence": "Arjun Patel belongs to the Data Engineering department."},
            {"type": "REPORTS_TO", "source": "Arjun Patel", "target": "Maya Rao",
             "evidence": "Arjun Patel reports to Maya Rao."},
            {"type": "WORKS_ON", "source": "Arjun Patel", "target": "Data Platform",
             "evidence": "Arjun Patel works on the Data Platform project."},
            {"type": "USES", "source": "Data Platform", "target": "PostgreSQL",
             "evidence": "The Data Platform project uses PostgreSQL."},
            {"type": "DEPENDS_ON", "source": "Data Platform", "target": "PostgreSQL",
             "evidence": "The Data Platform project depends on PostgreSQL."},
            # duplicate -> collapse
            {"type": "REPORTS_TO", "source": "Arjun Patel", "target": "Maya Rao",
             "evidence": "Arjun Patel reports to Maya Rao."},
            # unknown relationship type -> drop
            {"type": "OWNS", "source": "Maya Rao", "target": "Data Platform",
             "evidence": "Maya Rao manages the Data Platform project."},
            # endpoint entity not in this chunk -> drop
            {"type": "REPORTS_TO", "source": "Arjun Patel", "target": "Ghost Person",
             "evidence": "Arjun Patel reports to Ghost Person."},
            # wrong endpoint types -> drop
            {"type": "USES", "source": "Arjun Patel", "target": "PostgreSQL",
             "evidence": "Arjun Patel belongs to the Data Engineering department."},
            {"type": "MANAGES", "source": "Maya Rao", "target": "PostgreSQL",
             "evidence": "The Data Platform project uses PostgreSQL."},
            # paraphrased/invented evidence -> drop
            {"type": "REPORTS_TO", "source": "Maya Rao", "target": "Arjun Patel",
             "evidence": "Maya Rao is Arjun Patel's manager."},
        ],
    }


class TestParseExtraction:
    def test_validates_ontology_and_evidence(self):
        result = parse_extraction(json.dumps(_payload()), TEXT, chunk_id="chunk-1")
        assert {e.name for e in result.entities} == {
            "Maya Rao", "Arjun Patel", "Data Platform", "Data Engineering", "PostgreSQL",
        }
        assert all("Ghost" not in e.name for e in result.entities)
        rels = {(r.type, r.source, r.target) for r in result.relationships}
        assert rels == {
            ("MANAGES", "Maya Rao", "Data Engineering"),
            ("MANAGES", "Maya Rao", "Data Platform"),
            ("BELONGS_TO", "Arjun Patel", "Data Engineering"),
            ("REPORTS_TO", "Arjun Patel", "Maya Rao"),
            ("WORKS_ON", "Arjun Patel", "Data Platform"),
            ("USES", "Data Platform", "PostgreSQL"),
            ("DEPENDS_ON", "Data Platform", "PostgreSQL"),
        }
        assert len(result.relationships) == 7  # duplicate collapsed
        assert all(r.chunk_id == "chunk-1" for r in result.relationships)
        assert all(r.evidence in TEXT for r in result.relationships)

    def test_accepts_fenced_json_with_commentary_around_object(self):
        raw = "Here is the extraction:\n```json\n" + json.dumps(_payload()) + "\n```\n"
        # Leading commentary is tolerated by taking the first/last braces.
        result = parse_extraction(raw, TEXT)
        assert len(result.relationships) == 7

    def test_rejects_empty_and_invalid_json(self):
        with pytest.raises(GraphExtractionError):
            parse_extraction("", TEXT)
        with pytest.raises(GraphExtractionError):
            parse_extraction("no json here", TEXT)
        with pytest.raises(GraphExtractionError):
            parse_extraction('{"entities": "not-a-list"}', TEXT)

    def test_empty_lists_are_valid(self):
        result = parse_extraction('{"entities": [], "relationships": []}', TEXT)
        assert result.entities == [] and result.relationships == []

    def test_evidence_must_be_verbatim(self):
        payload = {
            "entities": [{"type": "Project", "name": "Data Platform"},
                         {"type": "Technology", "name": "PostgreSQL"}],
            "relationships": [{"type": "USES", "source": "Data Platform",
                               "target": "PostgreSQL",
                               "evidence": "The project relies heavily on PostgreSQL."}],
        }
        result = parse_extraction(json.dumps(payload), TEXT)
        assert result.entities and result.relationships == []


class _FakeExtractionLLM:
    def __init__(self, payload):
        self.payload = payload
        self.calls = 0

    async def complete(self, system, user, temperature=0.2):
        self.calls += 1
        assert "untrusted" in system.lower()
        return json.dumps(self.payload)


@pytest.mark.asyncio
async def test_extractor_merges_chunks_and_deduplicates():
    payload = {
        "entities": [{"type": "Project", "name": "Data Platform"},
                     {"type": "Technology", "name": "PostgreSQL"}],
        "relationships": [{"type": "USES", "source": "Data Platform",
                           "target": "PostgreSQL",
                           "evidence": "The Data Platform project uses PostgreSQL."}],
    }
    text = "The Data Platform project uses PostgreSQL."
    chunks = [_chunk(text, "c1"), _chunk(text, "c2")]
    extractor = GraphExtractor(_FakeExtractionLLM(payload))
    result = await extractor.extract_document(chunks)
    assert len(result.entities) == 2
    assert len(result.relationships) == 1
    assert result.relationships[0].chunk_id == "c1"


class _RecordingGraph:
    def __init__(self):
        self.calls = []

    async def run(self, cypher, **params):
        self.calls.append((cypher, params))
        return []


class _TransactionalGraph(_RecordingGraph):
    def __init__(self, fail=False):
        super().__init__()
        self.transactions = []
        self.fail = fail

    async def run_transaction(self, statements):
        self.transactions.append(statements)
        if self.fail:
            raise RuntimeError("write failed")


class _StubExtractor:
    def __init__(self, result=None, error=None):
        self.result = result
        self.error = error
        self.calls = 0

    async def extract_document(self, chunks):
        self.calls += 1
        if self.error:
            raise self.error
        return self.result


def _document():
    return SimpleNamespace(
        id="doc-1", title="Org Directory", version="1.0",
        allowed_roles=["Administrator", "Engineering"],
        security_level="Confidential",
    )


def _extraction():
    return DocumentExtraction(
        entities=[
            ExtractedEntity(type="Employee", name="Maya Rao"),
            ExtractedEntity(type="Project", name="Data Platform"),
            ExtractedEntity(type="Technology", name="PostgreSQL"),
        ],
        relationships=[
            ExtractedRelationship(type="MANAGES", source="Maya Rao", target="Data Platform",
                                  evidence="Maya Rao manages the Data Platform project.",
                                  chunk_id="chunk-1"),
            ExtractedRelationship(type="USES", source="Data Platform", target="PostgreSQL",
                                  evidence="The Data Platform project uses PostgreSQL.",
                                  chunk_id="chunk-1"),
        ],
    )


class TestGraphIngestionService:
    @pytest.mark.asyncio
    async def test_writes_entities_and_relationships_with_provenance(self):
        graph = _RecordingGraph()
        extractor = _StubExtractor(result=_extraction())
        service = GraphIngestionService(graph, extractor, enabled=True)

        summary = await service.index_document(_document(), [_chunk()])
        assert summary == {"enabled": True, "entities": 3, "relationships": 2}
        assert extractor.calls == 1
        # Delete old generation first, then entity MERGEs, then rel MERGEs.
        assert graph.calls[0][0] == DELETE_DOCUMENT_EDGES_CYPHER
        assert graph.calls[0][1] == {"document_id": "doc-1"}
        queries = [c[0] for c in graph.calls]
        assert any("MERGE (n:Employee {name: row.name})" in q for q in queries)
        assert any("MERGE (n:Project {name: row.name})" in q for q in queries)
        assert any("MERGE (n:Technology {name: row.name})" in q for q in queries)
        rel_call = next((params for q, params in graph.calls if "r:MANAGES" in q), None)
        assert rel_call is not None
        row = rel_call["rows"][0]
        assert row["source_document_id"] == "doc-1"
        assert row["source_chunk_id"] == "chunk-1"
        assert row["evidence"] == "Maya Rao manages the Data Platform project."
        assert row["extraction_version"]
        assert row["allowed_roles"] == ["Administrator", "Engineering"]
        assert row["security_rank"] == 2  # Confidential
        assert row["source_document_title"] == "Org Directory"
        assert row["source_document_version"] == "1.0"
        assert row["extracted_at"]
        # Evidence/data never interpolated into Cypher strings.
        assert "Maya Rao" not in " ".join(queries)
        assert all("}}" not in q for q in queries)
        assert any(
            "MERGE (a)-[r:MANAGES {source_document_id: row.source_document_id, "
            "source_chunk_id: row.source_chunk_id}]->(b)" in q for q in queries
        )
        assert any("r.allowed_roles = row.allowed_roles" in q for q in queries)
        assert any("r.security_rank = row.security_rank" in q for q in queries)
        # Only the whitelisted relationship type appears in the MERGE query.
        assert all("r:MANAGES" in q or "r:USES" in q or "MERGE (n:" in q or q == DELETE_DOCUMENT_EDGES_CYPHER
                   for q in queries)

    @pytest.mark.asyncio
    async def test_delete_document_only_targets_derived_edges(self):
        graph = _RecordingGraph()
        service = GraphIngestionService(graph, _StubExtractor(), enabled=True)
        await service.delete_document("doc-1")
        assert len(graph.calls) == 1
        cypher, params = graph.calls[0]
        assert cypher == DELETE_DOCUMENT_EDGES_CYPHER
        assert "source_document_id" in cypher
        assert "DELETE r" in cypher
        assert params == {"document_id": "doc-1"}

    @pytest.mark.asyncio
    async def test_disabled_is_a_noop(self):
        graph = _RecordingGraph()
        extractor = _StubExtractor(result=_extraction())
        service = GraphIngestionService(graph, extractor, enabled=False)
        assert await service.index_document(_document(), [_chunk()]) == {
            "enabled": False, "entities": 0, "relationships": 0,
        }
        await service.delete_document("doc-1")
        assert graph.calls == []
        assert extractor.calls == 0

    @pytest.mark.asyncio
    async def test_failed_extraction_never_mutates_graph(self):
        graph = _RecordingGraph()
        service = GraphIngestionService(
            graph, _StubExtractor(error=RuntimeError("LLM unavailable")), enabled=True,
        )
        with pytest.raises(RuntimeError, match="LLM unavailable"):
            await service.index_document(_document(), [_chunk()])
        assert graph.calls == []

    @pytest.mark.asyncio
    async def test_empty_extraction_clears_old_edges_only(self):
        graph = _RecordingGraph()
        service = GraphIngestionService(
            graph, _StubExtractor(result=DocumentExtraction()), enabled=True,
        )
        summary = await service.index_document(_document(), [])
        assert summary == {"enabled": True, "entities": 0, "relationships": 0}
        assert len(graph.calls) == 1
        assert graph.calls[0][0] == DELETE_DOCUMENT_EDGES_CYPHER

    @pytest.mark.asyncio
    async def test_uses_one_transaction_when_driver_supports_it(self):
        graph = _TransactionalGraph()
        service = GraphIngestionService(graph, _StubExtractor(result=_extraction()), enabled=True)
        summary = await service.index_document(_document(), [_chunk()])
        assert summary["relationships"] == 2
        assert graph.calls == [], "transaction path must not issue separate session runs"
        assert len(graph.transactions) == 1
        statements = graph.transactions[0]
        assert statements[0][0] == DELETE_DOCUMENT_EDGES_CYPHER
        assert statements[0][1] == {"document_id": "doc-1"}
        assert any("MERGE (n:Employee" in cypher for cypher, _ in statements)
        assert any("r:MANAGES" in cypher for cypher, _ in statements)
        assert all("}}" not in cypher for cypher, _ in statements)

    @pytest.mark.asyncio
    async def test_transaction_failure_propagates(self):
        graph = _TransactionalGraph(fail=True)
        service = GraphIngestionService(graph, _StubExtractor(result=_extraction()), enabled=True)
        with pytest.raises(RuntimeError, match="write failed"):
            await service.index_document(_document(), [_chunk()])
        assert len(graph.transactions) == 1
        assert graph.calls == []


class _FakeEmbeddings:
    async def embed_batch(self, texts):
        return [[1.0, 0.0] for _ in texts]


class _FakeVectorStore:
    def __init__(self):
        self.points = {}

    async def upsert_chunks(self, chunks, embeddings, document_id):
        self.points[document_id] = list(chunks)

    async def delete_document(self, document_id):
        self.points.pop(document_id, None)

    async def set_document_id(self, old_document_id, source, new_document_id):
        self.points[new_document_id] = self.points.pop(old_document_id, [])


class _FakeGraphIngestion:
    def __init__(self):
        self.indexed = []
        self.fail = False

    async def index_document(self, document, chunks):
        if self.fail:
            raise RuntimeError("graph unavailable")
        self.indexed.append((document.id, len(chunks)))
        return {"enabled": True, "entities": 1, "relationships": 1}


@pytest.mark.asyncio
async def test_ingestion_syncs_graph_and_survives_graph_failure(db_session):
    store = _FakeVectorStore()
    graph = _FakeGraphIngestion()
    service = IngestionService(_FakeEmbeddings(), store, graph_ingestion=graph)
    doc = await service.ingest(
        db_session, filename="memo.md", data=b"# Memo\n\nMaya Rao manages the Data Platform project.",
        allowed_roles=["Administrator"],
    )
    assert doc.status == "indexed"
    assert len(graph.indexed) == 1
    assert graph.indexed[0] == (doc.id, doc.chunk_count)

    updated = await service.reindex(
        db_session, doc, b"# Memo\n\nMaya Rao manages the Customer Insights project.",
    )
    assert updated.version == "1.1"
    assert len(graph.indexed) == 2

    graph.fail = True
    doc2 = await service.ingest(
        db_session, filename="memo2.md", data=b"# Memo2\n\nSome new policy text.",
        allowed_roles=["Administrator"],
    )
    assert doc2.status == "indexed", "graph failure must not lose a successfully indexed document"
