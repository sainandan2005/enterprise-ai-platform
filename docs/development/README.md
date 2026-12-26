# Development Guide

This guide is for running, testing, and extending the platform locally. Start with
the [Quickstart](../../README.md#quickstart); architectural detail is in
[Architecture](../architecture/README.md); known gaps are in
[Limitations](../limitations.md).

## Repository layout

```
backend/app/
  api/          FastAPI routers (thin — no business logic)
  agents/       LangGraph orchestration (classify → plan → execute → aggregate)
  rag/          ingestion, chunking, metadata, vector store, context engineering, prompt builder, query enhancement
  retrieval/    strategies (vector/hybrid) + pipeline orchestrator
  reranking/    cross-encoder client (isolated service)
  embeddings/   embedding service client (isolated service)
  tools/        SQL, GraphRAG, calculator, filesystem tools + validation + LLM client
  graph/        Neo4j client + graph seed
  security/     JWT, RBAC, metadata authorization
  evaluation/   benchmark service, metrics, trajectory scoring, gate logic, dataset
  observability/ logging, metrics, tracing
  database/     SQLAlchemy engine/session + business schema bootstrap
  models/       SQLAlchemy ORM models + Pydantic schemas
  mcp/          MCP stdio servers (RAG, SQL, Graph, Filesystem)
  services/     dependency container
  config.py     pydantic-settings configuration
  seed.py       demo seeder
backend/scripts/eval_gate.py   live benchmark/gate + recorded-baseline replay
backend/tests/                 unit, integration, e2e, evaluation baseline
frontend/                      Next.js App Router UI
services/                      embedding-service, reranker-service (FastAPI)
observability/                 prometheus / grafana provisioning / otel collector config
scripts/                       PowerShell dev helpers (dev-up, dev-down)
docs/                          this documentation suite
specs/                         engineering specifications
```

## Local setup

```bash
cp .env.example .env          # set LLM_BASE_URL, LLM_API_KEY, LLM_MODEL, SECRET_KEY, NEO4J_PASSWORD, SEED_DEFAULT_PASSWORD
docker compose up -d postgres qdrant neo4j embedding-service reranker-service
cd backend
python -m pip install -r requirements.txt -r requirements-dev.txt
python -m app.seed
python -m uvicorn app.main:app --reload --port 8000
```

In another terminal:

```bash
cd frontend
npm ci
npm run dev
```

Notes:

- `requirements-dev.txt` contains pytest and pytest-asyncio. It is required to run
  the tests; `requirements.txt` alone is enough to run the app.
- The backend reads `.env` from `backend/.env` or the repository root. Without
  `SECRET_KEY`, auth endpoints raise and the integration/e2e tests fail; without a
  valid `LLM_BASE_URL` / `LLM_API_KEY` / `LLM_MODEL`, LLM-backed answers cannot be
  generated and the client raises an `LLMError` naming the missing variables.
- `python -m app.seed` creates missing demo users and business rows, and
  chunks/embeds/indexes the eight sample documents into Qdrant when the embedding
  service and Qdrant are reachable. It does not seed Neo4j (the graph starts empty). It is idempotent and
  re-indexes missing vectors; if infra is unavailable it prints a skip message and
  leaves documents pending for the next run. Existing demo users' passwords are never
  reset. `SEED_DEFAULT_PASSWORD` is required outside development; in development an
  unset value generates a random one-time password for new accounts and prints it. See
  [Limitations § Seeding and demo data](../limitations.md#seeding-and-demo-data).
- `scripts/dev-up.ps1` is a convenience wrapper around infra + seed + local servers. It
  waits for model health, runs the seeder (including sample-document indexing), and
  prints the correct `<SEED_DEFAULT_PASSWORD>-<role-lowercase>` credential scheme. Use
  the manual steps above if you prefer.

## Coding standards

Follow [`specs/coding-standards.md`](../../specs/coding-standards.md):

- SOLID; frameworks are implementation details, never business-logic dependencies
- Small focused modules (~≤300 lines); descriptive names (`build_prompt`, not `process`)
- Dependency injection over construction: services receive dependencies (see
  `app/services/Container`)
- Structured JSON logging with correlation IDs on every stage
- Docstrings explain *why*; comments never restate code
- The specs describe required behaviour. When the implementation deliberately deviates,
  record why in [`implementation-notes.md`](./implementation-notes.md).

## Adding a retrieval strategy

1. Subclass `RetrievalStrategy` in `app/retrieval/strategies.py`
2. Implement `async def retrieve(query, query_vector, user, top_n, filters)` returning
   `list[RetrievedChunk]`; always apply the caller's `UserProfile` security filter
   (`VectorStore._security_filter`) before ranking
3. Register it in `RetrievalStrategyFactory`'s registry
4. Set `RETRIEVAL_STRATEGY=<name>` in the environment
5. Add unit + integration tests under `backend/tests/` and, if it can be selected from
   the API, an integration test that exercises the strategy override

Today the factory registers exactly two names: `vector` and `hybrid`. `hybrid` is the
default; `keyword` is not a standalone strategy.

## Adding a tool

1. Implement it in `app/tools/` (e.g. `sql_tool.py`, `graph_tool.py`) with an explicit
   input-validation boundary
2. Add it to the agent's `_execute_one` dispatcher and the plan map in `app/agents/`
3. If the tool accepts raw queries, validate them and document the guard's limits; a
   lexical allowlist or regex is defense-in-depth, not a security boundary. Follow the
   SQL tool's pattern (tokenizer + explicit table allowlist + `LIMIT` clamp) where
   practical, and still assume a read-only database role in any real deployment
4. Expose it as an MCP tool in `app/mcp/<name>_server.py` (optional; use
   `resolve_user(user_email)` when identity matters)
5. Add a route under `app/api/` if it needs an HTTP surface
6. Add tests and update [Limitations](../limitations.md) if it introduces known gaps

## Adding an MCP server

1. Create `app/mcp/<name>_server.py` with `FastMCP("<name>")` and `@mcp.tool()` functions
2. Use `resolve_user(user_email)` from `app/mcp/common.py` when the tool needs an
   identity; remember that this identity is caller-supplied, not authenticated
3. Run it from `backend/`: `python -m app.mcp.<name>_server`
4. Document its tools and trust model in [Architecture § MCP servers](../architecture/README.md#mcp-servers)

MCP servers are stdio processes that use the in-process container; they are not
containers and do not call the REST API.

## Testing

```bash
cd backend
pytest                  # 387 non-live tests: 328 unit + 59 integration/e2e
pytest -m live          # 5 live-infrastructure tests (Docker stack required)
```

- **Unit tests** (`tests/unit/`): pure logic with fakes — chunking, retrieval
  strategies, query enhancement, metrics, validators, LLM client, evaluation gate.
- **Integration tests** (`tests/integration/`): API, ingestion, retrieval, reranking,
  evaluation, reindex, seed, and security-hardening flows via httpx/FastAPI and a
  SQLite-backed or faked database. The live tests in `test_live_infra.py` are the
  exception.
- **E2E tests** (`tests/e2e/`): full chat workflows through the API with faked model
  services.
- **Live tests**: marked `@pytest.mark.live`, deselected by default via `pytest.ini`
  (`addopts = -q -m "not live"`). They assume `docker compose up -d` (or at least the
  infra + AI services) and a seeded stack: PostgreSQL on host port 5433, Qdrant on
  6333, Neo4j, embedding on 8001, reranker on 8002.

Pytest loads settings from `.env` as well as the environment. CI runs:

```yaml
env:
  SECRET_KEY: ci-secret-key
  DATABASE_URL: sqlite+aiosqlite:///./ci_test.db
run: pytest -q --tb=short
```

Locally, make sure `SECRET_KEY` is set (for example via your `.env`). Without it, all
auth-dependent integration/e2e tests fail with "SECRET_KEY is not configured".
The hermetic suite needs no LLM provider secret: `tests/conftest.py` supplies dummy
`LLM_API_KEY`, `LLM_MODEL`, and `LLM_BASE_URL` defaults and the tests use faked
providers. CI passes no LLM secret.

Frontend checks:

```bash
cd frontend
npx tsc --noEmit
npm run lint
npm run build
```

There is no frontend unit/e2e test suite at this commit; type-check, lint, and build
are the CI gates.

## Evaluation development

- Dataset: `backend/app/evaluation/datasets/retrieval_benchmark.json` — 57 questions
  over 8 seeded documents (49 answerable, 8 unanswerable).
- Baseline: `backend/tests/evaluation/baseline.json`, recorded with `--repeats 2` on
  an **earlier provider/model stack** and **before** the latest metric/context-alignment
  fixes and the provider-neutral config fields. It was not re-recorded; see
  [Limitations § Evaluation](../limitations.md#evaluation). Re-record it on your
  configured stack before treating a live comparison as a quality gate.
- Gate: run from `backend/`:

  ```bash
  python scripts/eval_gate.py                     # live run and compare
  python scripts/eval_gate.py --update-baseline   # accept a new baseline (your configured stack only)
  python scripts/eval_gate.py --repeats 3         # average three live runs
  python scripts/eval_gate.py --metrics-file run.json
  ```

- CI replay (no infra, no LLM):

  ```bash
  cd backend
  python scripts/eval_gate.py --metrics-file tests/evaluation/baseline.json --check-only
  ```

- The live benchmark is manual and needs `LLM_BASE_URL`, `LLM_API_KEY`, and `LLM_MODEL`
  configured, plus the seeded corpus indexed.
  The seeder now indexes the eight `seed-*` documents when Qdrant and the embedding
  service are reachable, so a healthy stack has the expected corpus (re-run the seeder
  if indexing was skipped). The deterministic replay in CI works without infra. See
  [Evaluation](../evaluation/README.md) for formulas and gate policy, and
  [Limitations § Evaluation](../limitations.md#evaluation).

## Documentation checks

Documentation changes should keep claims aligned with the code at HEAD:

- Links in `README.md`, `docs/**`, and `.github/**` should resolve within the repository
  (relative links for repo files; absolute `https://github.com/sainandan2005/enterprise-ai-platform/...`
  only when linking outside the repo, e.g. from the profile blurb).
- Anchor links should match the heading slugs (GitHub-flavoured Markdown: lowercase,
  spaces → hyphens, punctuation removed). The main README and architecture page avoid
  emoji in headings so anchors stay stable.
- Test counts, benchmark size, container count, and the state of known gaps are repeated
  in several places. When they change, update `README.md`,
  `docs/limitations.md`, and the relevant guide in the same commit. The
  "Maintaining this page" section of
  [Limitations](../limitations.md#maintaining-this-page) lists the places that repeat
  each major claim.
- The Mermaid sources in `docs/architecture/diagrams/` are documentation too; fix them
  when the flow changes.

## Implementation notes & deviations

See [implementation-notes.md](./implementation-notes.md) for deliberate choices a spec
reader might not expect: provider-neutral `LLM_BASE_URL`/`LLM_API_KEY`/`LLM_MODEL`
configuration, query enhancement defaulting
to off (FR-015), `relationship_query` planning two tools (FR-028), live tests being
opt-in (FR-050), streaming bypassing the graph's aggregate node, demo password
handling, the design of the chat surface, and how the UI derives cited sources from
`[Source N]` markers.
