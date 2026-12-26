"""Shared fixtures: in-memory database, fake AI providers, and a test app (FR-049).

Unit/integration tests run hermetically — Qdrant uses local in-memory storage,
embedding/reranker/LLM are deterministic fakes, so no infrastructure is needed.
"""
import os
import sys
import json
from pathlib import Path

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

os.environ.setdefault("DATABASE_URL", "sqlite+aiosqlite:///./test_eap.db")
os.environ.setdefault("LLM_API_KEY", "test-key")
os.environ.setdefault("LLM_MODEL", "test-model")
os.environ.setdefault("LLM_BASE_URL", "https://llm.example.test/v1")

from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine  # noqa: E402

from app.config import get_settings  # noqa: E402
from app.database import Base  # noqa: E402
from app.main import app  # noqa: E402
from app.models.orm import User  # noqa: E402
from app.security import hash_password  # noqa: E402


class FakeLLM:
    """Deterministic LLM stand-in for tests and offline runs."""

    async def complete(self, system: str, user: str, temperature: float = 0.2) -> str:
        lowered = system.lower()
        if "classify" in lowered:
            q = user.lower()
            if "revenue" in q or "employee" in q or "leave balance" in q:
                return "structured_data"
            if "reports to" in q or "works on" in q or "manages" in q or "who reports" in q:
                return "relationship_query"
            return "enterprise_documents"
        if "single-hop relationship lookup" in lowered or "relationship_types" in lowered:
            # Fake graph planner: one fixed lookup; FakeGraphClient returns a row.
            return json.dumps({
                "relationship_types": ["REPORTS_TO"],
                "entity_name": "Alice Chen",
                "direction": "incoming",
            })
        if "select" in lowered and "postgresql" in lowered:
            return "SELECT name, budget FROM departments LIMIT 50"
        if "cypher" in lowered:
            return "MATCH (e:Employee)-[:REPORTS_TO]->(m:Employee) RETURN e.name, m.name LIMIT 25"
        return "Based on the provided evidence, here is a grounded answer. [Source 1]"

    async def stream(self, system: str, user: str, temperature: float = 0.2):
        for token in ["Based ", "on ", "evidence. ", "[Source 1]"]:
            yield token


class FakeEmbeddings:
    dimension = 8

    async def embed(self, text: str) -> list[float]:
        return self._vector(text)

    async def embed_batch(self, texts: list[str]) -> list[list[float]]:
        return [self._vector(t) for t in texts]

    def _vector(self, text: str) -> list[float]:
        tokens = text.lower().split()
        base = [0.0] * self.dimension
        for token in tokens:
            base[hash(token) % self.dimension] += 1.0
        norm = sum(v * v for v in base) ** 0.5 or 1.0
        return [v / norm for v in base]


class FakeReranker:
    async def rerank(self, query: str, candidates: list, top_k: int):
        return candidates[:top_k]


@pytest_asyncio.fixture
async def db_engine(tmp_path):
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path}/t.db")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield engine
    await engine.dispose()


@pytest_asyncio.fixture
async def db_session(db_engine):
    factory = async_sessionmaker(db_engine, expire_on_commit=False)
    async with factory() as session:
        yield session


@pytest_asyncio.fixture
async def admin_user(db_session):
    user = User(
        email="admin@test.local", full_name="Admin Test", role="Administrator",
        department="Engineering", hashed_password=hash_password("password123"),
    )
    db_session.add(user)
    await db_session.commit()
    return user


@pytest_asyncio.fixture
async def employee_user(db_session):
    user = User(
        email="emp@test.local", full_name="Emp Test", role="Employee",
        department="HR", hashed_password=hash_password("password123"),
    )
    db_session.add(user)
    await db_session.commit()
    return user


# ---------------------------------------------------------------------------
# Application fixture
# ---------------------------------------------------------------------------

_SQLITE_DDL = [
    "CREATE TABLE IF NOT EXISTS departments (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT UNIQUE, country TEXT, budget REAL)",
    "CREATE TABLE IF NOT EXISTS employees (id INTEGER PRIMARY KEY AUTOINCREMENT, full_name TEXT, email TEXT UNIQUE, role TEXT, department_id INTEGER, manager_id INTEGER, country TEXT, hired_on TEXT)",
    "CREATE TABLE IF NOT EXISTS projects (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT UNIQUE, department_id INTEGER, budget REAL, status TEXT)",
    "CREATE TABLE IF NOT EXISTS revenue (id INTEGER PRIMARY KEY AUTOINCREMENT, quarter TEXT, year INTEGER, department_id INTEGER, amount REAL)",
    "CREATE TABLE IF NOT EXISTS leave_balances (id INTEGER PRIMARY KEY AUTOINCREMENT, employee_id INTEGER UNIQUE, annual_days INTEGER, used_days INTEGER)",
]


@pytest_asyncio.fixture
async def client(db_engine, tmp_path, monkeypatch):
    """HTTP test client with hermetic DI: fake LLM/embeddings/reranker, local Qdrant."""
    from sqlalchemy import text

    from app.database import get_db
    from app.embeddings import EmbeddingProviderFactory
    from app.reranking import RerankerFactory
    from app.tools.llm import LLMFactory

    # Use the fixture engine for the app's session factory.
    from app import database as database_module

    test_factory = async_sessionmaker(db_engine, expire_on_commit=False)
    monkeypatch.setattr(database_module, "engine", db_engine)
    monkeypatch.setattr(database_module, "async_session_factory", test_factory)

    async def override_get_db():
        async with test_factory() as session:
            yield session

    # Business DDL adapted for SQLite.
    from app.database import business_schema
    monkeypatch.setattr(business_schema, "DDL_STATEMENTS", _SQLITE_DDL)

    # Create all tables (ORM + business) on the test engine.
    async with db_engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
        for statement in _SQLITE_DDL:
            await conn.execute(text(statement))

    # Swappable fakes.
    monkeypatch.setattr(EmbeddingProviderFactory, "create", staticmethod(lambda client=None: FakeEmbeddings()))
    monkeypatch.setattr(RerankerFactory, "create", staticmethod(lambda client=None: FakeReranker()))
    monkeypatch.setattr(LLMFactory, "create", staticmethod(lambda client=None: FakeLLM()))

    class FakeGraphClient:
        async def health(self):
            return {"status": "ok"}

        async def close(self):
            return None

        async def run(self, cypher, **params):
            return [{"employee": "Bob Kumar", "manager": "Alice Chen"}]

        async def seed(self):
            return None

    from app import services as services_module

    original_init = services_module.Container.__init__

    def patched_init(self):
        original_init(self)
        self.graph_client = FakeGraphClient()
        from app.agents import OrchestrationAgent
        from app.tools.graph_tool import GraphRAGTool

        self.graph_tool = GraphRAGTool(self.graph_client, self.llm)
        self.agent = OrchestrationAgent(self.llm, self.retrieval, self.sql_tool, self.graph_tool)

    monkeypatch.setattr(services_module.Container, "__init__", patched_init)

    # Route VectorStore construction to a local in-memory Qdrant.
    from qdrant_client import AsyncQdrantClient

    from app.rag import vector_store as vs_module

    qdrant_local = AsyncQdrantClient(path=str(tmp_path / "qdrant-local"))
    real_vector_store_init = vs_module.VectorStore.__init__

    def fake_vector_store_init(self, host=None, port=None, collection=None, dimension=None, client=None):
        real_vector_store_init(
            self, collection=collection, dimension=FakeEmbeddings.dimension, client=qdrant_local
        )

    monkeypatch.setattr(vs_module.VectorStore, "__init__", fake_vector_store_init)

    # Build the container explicitly (ASGITransport skips lifespan).
    container = services_module.Container()
    await container.startup()
    app.state.container = container
    app.dependency_overrides[get_db] = override_get_db

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as http:
        yield http
    app.dependency_overrides.clear()
