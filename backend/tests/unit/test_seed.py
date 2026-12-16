"""Hermetic tests for the seed helpers, seed ingestion, and non-destructive graph seed.

These use an in-memory SQLite database and fake embedding/vector stores, so
they need no PostgreSQL, Qdrant, Neo4j, or embedding service.
"""
import hashlib
from types import SimpleNamespace

import pytest
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from app.database import Base
from app.graph import SEED_CYPHER, GraphClient
from app.models.orm import Document, User
from app.rag.ingestion import IngestionService
from app.security import hash_password, verify_password
from app.seed import (
    ALL_ROLES,
    DEMO_USERS,
    SAMPLE_DOCUMENTS,
    configured_seed_password,
    ingest_seed_documents,
    resolve_seed_password,
    seed_documents,
    seed_users,
)


@pytest.fixture
async def memory_session():
    """A disposable in-memory SQLite session (no tmp_path required)."""
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with factory() as session:
        yield session
    await engine.dispose()


class FakeEmbeddings:
    async def embed_batch(self, texts):
        return [[1.0, 0.0, 0.0, 0.0] for _ in texts]


class FakeVectorStore:
    """Minimal stand-in for VectorStore's public write API."""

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

    async def verify_diagnostics(self, document_id=None, include_vectors=False):
        return {"points": list(self.points.get(document_id, [])) if document_id else []}


class FakeGraphClient:
    def __init__(self, health_status="ok"):
        self.health_status = health_status
        self.seeded = False
        self.closed = False
        self.health_calls = 0

    async def health(self):
        self.health_calls += 1
        if self.health_status == "ok":
            return {"status": "ok"}
        return {"status": "error", "detail": "neo4j down"}

    async def seed(self):
        self.seeded = True

    async def close(self):
        self.closed = True


class FakeContainer:
    def __init__(self, ingestion=None, vector_store=None, fail_startup=False):
        self.ingestion = ingestion
        self.vector_store = vector_store
        self.fail_startup = fail_startup
        self.started = False
        self.closed = False

    async def startup(self):
        if self.fail_startup:
            raise RuntimeError("embedding service unreachable")
        self.started = True

    async def shutdown(self):
        self.closed = True


async def _memory_factory():
    """A fresh in-memory SQLite factory shared across sessions for seed-flow tests."""
    engine = create_async_engine(
        "sqlite+aiosqlite:///:memory:",
        poolclass=StaticPool,
    )
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
        # SQLite-compatible mirrors of the business tables that init_db creates.
        for statement in (
            "CREATE TABLE IF NOT EXISTS departments (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT UNIQUE, country TEXT, budget REAL)",
            "CREATE TABLE IF NOT EXISTS employees (id INTEGER PRIMARY KEY AUTOINCREMENT, full_name TEXT, email TEXT UNIQUE, role TEXT, department_id INTEGER, manager_id INTEGER, country TEXT, hired_on TEXT)",
            "CREATE TABLE IF NOT EXISTS projects (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT UNIQUE, department_id INTEGER, budget REAL, status TEXT)",
            "CREATE TABLE IF NOT EXISTS revenue (id INTEGER PRIMARY KEY AUTOINCREMENT, quarter TEXT, year INTEGER, department_id INTEGER, amount REAL, UNIQUE (quarter, year, department_id))",
            "CREATE TABLE IF NOT EXISTS leave_balances (id INTEGER PRIMARY KEY AUTOINCREMENT, employee_id INTEGER UNIQUE, annual_days INTEGER, used_days INTEGER)",
        ):
            await conn.execute(text(statement))
    return engine, async_sessionmaker(engine, expire_on_commit=False)


# -- password policy ---------------------------------------------------------


def test_resolve_seed_password_requires_value_outside_development():
    with pytest.raises(RuntimeError):
        resolve_seed_password("production", None)
    with pytest.raises(RuntimeError):
        resolve_seed_password("staging", "   ")
    base, generated = resolve_seed_password("production", "configured-base")
    assert base == "configured-base"
    assert generated is False


def test_resolve_seed_password_generates_a_random_development_fallback():
    base_one, generated_one = resolve_seed_password("development", None)
    base_two, generated_two = resolve_seed_password("development", "")
    assert generated_one is True and generated_two is True
    assert base_one and base_two
    assert base_one != base_two
    assert "demo-password-change-me" not in (base_one, base_two)


def test_configured_seed_password_reads_environment(monkeypatch):
    monkeypatch.setenv("SEED_DEFAULT_PASSWORD", "from-environment")
    assert configured_seed_password() == "from-environment"


# -- users -------------------------------------------------------------------


@pytest.mark.asyncio
async def test_seed_users_creates_demo_accounts_once_and_never_resets_passwords(memory_session):
    created = await seed_users(memory_session, "first-base")
    assert created == [email for email, _, _, _ in DEMO_USERS]

    admin = (await memory_session.execute(
        select(User).where(User.email == "admin@corp.local")
    )).scalar_one()
    assert verify_password("first-base-administrator", admin.hashed_password)
    assert admin.role == "Administrator"

    created_again = await seed_users(memory_session, "second-base")
    assert created_again == []

    admin = (await memory_session.execute(
        select(User).where(User.email == "admin@corp.local")
    )).scalar_one()
    assert verify_password("first-base-administrator", admin.hashed_password)
    assert not verify_password("second-base-administrator", admin.hashed_password)


@pytest.mark.asyncio
async def test_seed_users_leaves_existing_accounts_untouched(memory_session):
    custom = User(
        email="admin@corp.local",
        full_name="Custom Admin",
        role="Employee",
        department="HR",
        hashed_password=hash_password("custom-password"),
    )
    memory_session.add(custom)
    await memory_session.commit()

    created = await seed_users(memory_session, "base")
    assert "admin@corp.local" not in created
    assert len(created) == len(DEMO_USERS) - 1

    admin = (await memory_session.execute(
        select(User).where(User.email == "admin@corp.local")
    )).scalar_one()
    assert verify_password("custom-password", admin.hashed_password)
    assert admin.full_name == "Custom Admin"
    assert admin.role == "Employee"


# -- documents ---------------------------------------------------------------


@pytest.mark.asyncio
async def test_seed_documents_is_idempotent_and_stores_real_checksums(memory_session):
    first = await seed_documents(memory_session)
    second = await seed_documents(memory_session)
    assert first == len(SAMPLE_DOCUMENTS) == 8
    assert second == 0

    rows = (await memory_session.execute(select(Document))).scalars().all()
    assert {row.id for row in rows} == {doc["id"] for doc in SAMPLE_DOCUMENTS}
    for row in rows:
        spec = next(doc for doc in SAMPLE_DOCUMENTS if doc["id"] == row.id)
        expected = hashlib.sha256(spec["body"].encode("utf-8")).hexdigest()
        assert row.checksum == expected
        assert row.status == "pending"
        assert row.allowed_roles == spec["allowed_roles"]
        assert row.security_level == spec["security_level"]


@pytest.mark.asyncio
async def test_ingest_seed_documents_indexes_all_docs_and_is_idempotent(memory_session):
    await seed_documents(memory_session)
    store = FakeVectorStore()
    container = SimpleNamespace(
        ingestion=IngestionService(FakeEmbeddings(), store),
        vector_store=store,
    )

    first = await ingest_seed_documents(container, db=memory_session)
    assert first == {"indexed": 8, "skipped": 0}

    rows = (await memory_session.execute(select(Document))).scalars().all()
    assert len(rows) == 8
    assert all(row.status == "indexed" and row.chunk_count >= 1 for row in rows)
    assert set(store.points) == {doc["id"] for doc in SAMPLE_DOCUMENTS}

    handbook = next(row for row in rows if row.id == "seed-hr-handbook")
    assert handbook.title == "HR Handbook"
    assert handbook.allowed_roles == ALL_ROLES
    assert handbook.checksum == hashlib.sha256(
        next(doc for doc in SAMPLE_DOCUMENTS if doc["id"] == "seed-hr-handbook")["body"].encode()
    ).hexdigest()
    chunk = store.points["seed-hr-handbook"][0]
    assert chunk.metadata.document_id == "seed-hr-handbook"
    assert chunk.metadata.security_level == "Internal"

    # Second run: DB says indexed, checksum matches, and Qdrant has points -> skip all.
    second = await ingest_seed_documents(container, db=memory_session)
    assert second == {"indexed": 0, "skipped": 8}

    # Vectors lost (fresh Qdrant volume): the affected doc is re-indexed, rest skipped.
    store.points.pop("seed-it-runbook")
    third = await ingest_seed_documents(container, db=memory_session)
    assert third == {"indexed": 1, "skipped": 7}
    assert "seed-it-runbook" in store.points


# -- graph seed --------------------------------------------------------------


def test_graph_seed_cypher_is_merge_only():
    upper = SEED_CYPHER.upper()
    assert "MERGE" in upper
    assert "DELETE" not in upper
    assert "CREATE" not in upper
    for expected in (
        "ENGINEERING", "ALICE CHEN", "RAG PLATFORM", "POSTGRESQL",
        "REPORTS_TO", "MANAGES", "WORKS_ON", "DEPENDS_ON",
    ):
        assert expected in upper
    assert upper.count("MERGE") >= 20


@pytest.mark.asyncio
async def test_graph_seed_runs_merge_query_without_wiping_graph():
    client = object.__new__(GraphClient)  # no driver connection needed
    calls = []

    async def fake_run(cypher, **params):
        calls.append((cypher, params))
        return []

    client.run = fake_run
    await client.seed()
    assert len(calls) == 1
    assert calls[0][0] is SEED_CYPHER
    assert "DETACH DELETE" not in calls[0][0].upper()


# -- end-to-end seed() flow with fake infrastructure -------------------------


@pytest.mark.asyncio
async def test_seed_flow_creates_users_indexes_docs_and_is_rerunnable(monkeypatch, capsys):
    import app.database as database_module
    import app.seed as seed_module
    import app.services as services_module

    engine, factory = await _memory_factory()

    async def fake_init_db():
        return None

    monkeypatch.setattr(seed_module, "init_db", fake_init_db)
    monkeypatch.setattr(seed_module, "async_session_factory", factory)
    # ingest_seed_documents imports the factory lazily from app.database.
    monkeypatch.setattr(database_module, "async_session_factory", factory)
    monkeypatch.setenv("SEED_DEFAULT_PASSWORD", "flow-base")

    store = FakeVectorStore()
    containers = []

    def make_container():
        created = FakeContainer(IngestionService(FakeEmbeddings(), store), store)
        containers.append(created)
        return created

    monkeypatch.setattr(services_module, "Container", make_container)
    graph = FakeGraphClient()
    monkeypatch.setattr(seed_module, "GraphClient", lambda: graph)

    await seed_module.seed()

    async with factory() as session:
        users = (await session.execute(select(User))).scalars().all()
        docs = (await session.execute(select(Document))).scalars().all()
    assert {user.email for user in users} == {email for email, _, _, _ in DEMO_USERS}
    admin = next(user for user in users if user.email == "admin@corp.local")
    assert verify_password("flow-base-administrator", admin.hashed_password)
    assert len(docs) == 8
    assert all(doc.status == "indexed" for doc in docs)
    assert set(store.points) == {doc["id"] for doc in SAMPLE_DOCUMENTS}
    assert graph.seeded and graph.closed
    assert containers[0].started and containers[0].closed

    first_run_ops = len(store.operations)
    await seed_module.seed()

    async with factory() as session:
        admin_again = (await session.execute(
            select(User).where(User.email == "admin@corp.local")
        )).scalar_one()
    assert verify_password("flow-base-administrator", admin_again.hashed_password)
    assert len(store.operations) == first_run_ops, "second seed run must skip all indexed docs"
    output = capsys.readouterr().out
    assert "existing passwords were left unchanged" in output
    assert "already up to date: 8" in output
    await engine.dispose()


@pytest.mark.asyncio
async def test_seed_flow_skips_indexing_when_infrastructure_is_unavailable(monkeypatch, capsys):
    import app.database as database_module
    import app.seed as seed_module
    import app.services as services_module

    engine, factory = await _memory_factory()

    async def fake_init_db():
        return None

    monkeypatch.setattr(seed_module, "init_db", fake_init_db)
    monkeypatch.setattr(seed_module, "async_session_factory", factory)
    monkeypatch.setattr(database_module, "async_session_factory", factory)
    monkeypatch.setenv("SEED_DEFAULT_PASSWORD", "flow-base")

    def unavailable_container():
        return FakeContainer(fail_startup=True)

    monkeypatch.setattr(services_module, "Container", unavailable_container)
    graph = FakeGraphClient()
    monkeypatch.setattr(seed_module, "GraphClient", lambda: graph)

    await seed_module.seed()  # must not raise; seed should not block backend startup

    async with factory() as session:
        docs = (await session.execute(select(Document))).scalars().all()
    assert len(docs) == 8
    assert all(doc.status == "pending" for doc in docs)
    assert graph.seeded
    output = capsys.readouterr().out
    assert "Document indexing skipped" in output
    assert "still pending" in output
    await engine.dispose()
