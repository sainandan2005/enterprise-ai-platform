"""Hermetic tests for in-place reindexing and seed-stub upsert in ingestion.

Uses an in-memory SQLite database and fake embedding/vector stores so no
PostgreSQL, Qdrant, or embedding service is required.
"""
import hashlib

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.database import Base
from app.models.orm import Document
from app.rag.ingestion import IngestionService


@pytest.fixture
async def memory_session():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with factory() as session:
        yield session
    await engine.dispose()


class FakeEmbeddings:
    def __init__(self):
        self.fail = False
        self.calls = 0

    async def embed_batch(self, texts):
        self.calls += 1
        if self.fail:
            raise RuntimeError("embedding service unavailable")
        return [[1.0, 0.0, 0.0, 0.0] for _ in texts]


class FakeVectorStore:
    """Tracks vectors by Qdrant document_id, including staging/re-key behaviour."""

    def __init__(self):
        self.points: dict[str, list] = {}
        self.operations: list[tuple] = []

    async def upsert_chunks(self, chunks, embeddings, document_id):
        storage_id = chunks[0].metadata.document_id if chunks else document_id
        self.points[storage_id] = list(chunks)
        self.operations.append(("upsert", storage_id))

    async def delete_document(self, document_id):
        self.points.pop(document_id, None)
        self.operations.append(("delete", document_id))

    async def set_document_id(self, old_document_id, source, new_document_id):
        self.operations.append(("rekey", old_document_id, new_document_id))
        if old_document_id in self.points:
            # Qdrant's set_payload rewrites document_id in every payload; mirror
            # that so chunk metadata reflects the re-keyed document id.
            self.points[new_document_id] = [
                chunk.model_copy(update={
                    "metadata": chunk.metadata.model_copy(
                        update={"document_id": new_document_id}
                    )
                })
                for chunk in self.points.pop(old_document_id)
            ]


def _texts(store: FakeVectorStore, document_id: str) -> str:
    return "\n".join(chunk.text for chunk in store.points.get(document_id, []))


@pytest.mark.asyncio
async def test_new_document_ingest_delegates_embeddings_and_populates_metadata(memory_session):
    embeddings = FakeEmbeddings()
    store = FakeVectorStore()
    service = IngestionService(embeddings, store)

    data = b"# Memo\n\nSmall memo text about policy."
    document = await service.ingest(
        memory_session, filename="memo.md", data=data, allowed_roles=["Administrator"],
    )

    assert embeddings.calls == 1
    assert document.status == "indexed"
    assert document.chunk_count >= 1
    assert set(store.points) == {document.id}
    chunk = store.points[document.id][0]
    assert chunk.metadata.document_id == document.id
    assert chunk.metadata.chunk_id
    assert chunk.metadata.parent_id
    assert chunk.metadata.title == "memo.md"
    assert chunk.metadata.allowed_roles == ["Administrator"]
    rows = (await memory_session.execute(select(Document))).scalars().all()
    assert [row.id for row in rows] == [document.id]


@pytest.mark.asyncio
async def test_failed_new_ingest_marks_row_failed(memory_session):
    embeddings = FakeEmbeddings()
    embeddings.fail = True
    store = FakeVectorStore()
    service = IngestionService(embeddings, store)

    with pytest.raises(RuntimeError, match="embedding service unavailable"):
        await service.ingest(
            memory_session, filename="memo.md", data=b"# Memo\n\nBody.",
        )

    rows = (await memory_session.execute(select(Document))).scalars().all()
    assert len(rows) == 1
    assert rows[0].status == "failed"
    assert "embedding service unavailable" in rows[0].error
    assert store.points == {}


@pytest.mark.asyncio
async def test_reindex_updates_the_existing_row_and_swaps_vectors(memory_session):
    store = FakeVectorStore()
    service = IngestionService(FakeEmbeddings(), store)

    old_data = b"# Policy\n\nOld leave text for employees."
    new_data = b"# Policy\n\nNew remote-work text for employees."
    document = await service.ingest(
        memory_session, filename="policy.md", data=old_data,
        title="Policy", allowed_roles=["Administrator", "Employee"],
    )
    document_id = document.id
    assert document.version == "1.0"
    assert "Old leave text" in _texts(store, document_id)

    updated = await service.reindex(memory_session, document, new_data)

    assert updated.id == document_id
    rows = (await memory_session.execute(select(Document))).scalars().all()
    assert [row.id for row in rows] == [document_id], "reindex must not create a duplicate row"
    assert updated.version == "1.1"
    assert updated.status == "indexed"
    assert updated.error is None
    assert updated.checksum == hashlib.sha256(new_data).hexdigest()
    assert updated.size_bytes == len(new_data)
    assert updated.chunk_count >= 1

    assert set(store.points) == {document_id}, "staging points must be re-keyed and cleaned up"
    assert "New remote-work text" in _texts(store, document_id)
    assert "Old leave text" not in _texts(store, document_id)
    assert ("delete", document_id) in store.operations
    assert any(
        op[0] == "rekey" and op[2] == document_id for op in store.operations
    )


@pytest.mark.asyncio
async def test_failed_reindex_keeps_previous_row_and_vectors(memory_session):
    embeddings = FakeEmbeddings()
    store = FakeVectorStore()
    service = IngestionService(embeddings, store)

    old_data = b"# Policy\n\nStable old content."
    new_data = b"# Policy\n\nReplacement content."
    document = await service.ingest(
        memory_session, filename="policy.md", data=old_data,
        title="Policy", allowed_roles=["Administrator"],
    )
    document_id = document.id
    old_version = document.version
    old_checksum = document.checksum
    old_chunk_count = document.chunk_count
    operations_before = list(store.operations)

    embeddings.fail = True
    with pytest.raises(RuntimeError, match="embedding service unavailable"):
        await service.reindex(memory_session, document, new_data)

    row = (await memory_session.execute(
        select(Document).where(Document.id == document_id)
    )).scalar_one()
    assert row.version == old_version
    assert row.checksum == old_checksum
    assert row.chunk_count == old_chunk_count
    assert row.status == "indexed"
    assert row.error is None
    assert "Stable old content" in _texts(store, document_id)
    assert "Replacement content" not in _texts(store, document_id)
    # The old generation was never deleted and no staging points remain.
    assert all(op[0] != "delete" for op in store.operations[len(operations_before):])
    assert set(store.points) == {document_id}


@pytest.mark.asyncio
async def test_ingest_with_existing_id_updates_stub_in_place(memory_session):
    """Seed-style ingestion: a pending stub row is updated, not duplicated."""
    stub = Document(
        id="seed-doc",
        title="Old title",
        source="old.md",
        file_type="md",
        checksum="seed",
        status="pending",
        department="HR",
        security_level="Internal",
        allowed_roles=["HR"],
    )
    memory_session.add(stub)
    await memory_session.commit()

    store = FakeVectorStore()
    service = IngestionService(FakeEmbeddings(), store)
    data = b"# HR Handbook\n\nEmployees receive 20 leave days."
    updated = await service.ingest(
        memory_session,
        filename="hr-handbook.md",
        data=data,
        title="HR Handbook",
        department="HR",
        security_level="Internal",
        allowed_roles=["Administrator", "HR"],
        document_id="seed-doc",
    )

    assert updated.id == "seed-doc"
    rows = (await memory_session.execute(select(Document))).scalars().all()
    assert [row.id for row in rows] == ["seed-doc"]
    assert updated.title == "HR Handbook"
    assert updated.status == "indexed"
    assert updated.checksum == hashlib.sha256(data).hexdigest()
    assert updated.allowed_roles == ["Administrator", "HR"]
    assert updated.chunk_count >= 1
    assert "20 leave days" in _texts(store, "seed-doc")
    assert set(store.points) == {"seed-doc"}

    # A later reindex of the seeded row bumps the version in place.
    updated_again = await service.reindex(memory_session, updated, data)
    assert updated_again.id == "seed-doc"
    assert updated_again.version == "1.1"
    rows = (await memory_session.execute(select(Document))).scalars().all()
    assert [row.id for row in rows] == ["seed-doc"]
