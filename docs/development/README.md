# Development Guide

## Repository layout

```
backend/app/
  api/          FastAPI routers (thin — no business logic)
  agents/       LangGraph orchestration (classify → plan → execute → aggregate)
  rag/          ingestion, chunking, metadata, context engineering, prompt builder
  retrieval/    strategies (vector/hybrid) + pipeline orchestrator
  reranking/    cross-encoder client (isolated service)
  embeddings/   embedding service client (isolated service)
  tools/        SQL, Graph, Calculator, Filesystem tools + validation
  graph/        Neo4j client + graph tool
  security/     JWT, RBAC, metadata authorization
  evaluation/   benchmark service + datasets
  observability/ logging, metrics, tracing
  database/     SQLAlchemy engine/models
  models/       Pydantic schemas
  mcp/          MCP servers (RAG, SQL, Graph, Filesystem)
```

## Coding standards

Follow `specs/coding-standards.md`:
- SOLID; frameworks are implementation details, never business-logic dependencies
- Small focused modules (~≤300 lines); descriptive names (`build_prompt`, not `process`)
- Dependency injection over construction: services receive dependencies (see `app/services/Container`)
- Structured JSON logging with correlation IDs on every stage
- Docstrings explain *why*, comments never restate code

## Adding a retrieval strategy

1. Subclass `RetrievalStrategy` in `app/retrieval/strategies.py`
2. Implement `async def retrieve(query, query_vector, user, top_n, filters)` returning `list[RetrievedChunk]`
3. Register in `RetrievalStrategyFactory` (constructor builds instances)
4. Set `RETRIEVAL_STRATEGY=<name>` in env
5. Add unit + integration tests under `backend/tests/`

## Adding a tool

1. Implement in `app/tools/` (e.g. `sql_tool.py`, `graph_tool.py`)
2. Add it to the agent's `_execute_one` dispatcher and to the plan map in `app/agents/`
3. Expose as MCP tool in `app/mcp/<name>_server.py` (optional)
4. Add a route under `app/api/` if needed

## Adding an MCP server

1. Create `app/mcp/<name>_server.py` with `FastMCP("<name>")` and `@mcp.tool()` functions
2. Use `resolve_user(user_email)` from `app/mcp/common.py` so identity propagates
3. Run standalone: `python -m app.mcp.<name>_server`

## Testing philosophy

- Unit tests: pure logic (validators, chunking, metrics) with fakes
- Integration tests: API + DB flows via httpx TestClient; live services only via `@pytest.mark.live`
- E2E: full chat workflows
- Run: `cd backend && pytest` or `pytest -m live` for the container-dependent suite

## Implementation notes & deviations

See [implementation-notes.md](./implementation-notes.md) for deliberate
choices a spec reader might not expect: query enhancement defaulting to off
(FR-015), relationship_query planning two tools (FR-028), live tests being
opt-in (FR-050), and demo password handling.
