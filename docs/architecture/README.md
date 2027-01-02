# Architecture

This page describes how the platform is put together at this commit and what happens
to a request from the browser to a cited answer. It is a **reference architecture**:
the code in `backend/app/`, `frontend/`, `services/`, and `docker-compose.yml` is the
source of truth; this page and the diagrams under
[`docs/architecture/diagrams/`](./diagrams/) are explanatory aids and are kept in sync
with it. Known gaps are in [`docs/limitations.md`](../limitations.md).

## Runtime topology

`docker compose up -d` starts **10 containers** on one bridge network (`eap`), defined
in [`docker-compose.yml`](../../docker-compose.yml):

| # | Container | Image / build | Role in the architecture | Host port(s) |
|---|-----------|---------------|--------------------------|--------------|
| 1 | `backend` | `backend/` | FastAPI application: routers, auth/RBAC, LangGraph agent, retrieval pipeline, ingestion, evaluation, MCP server code, admin API. Runs `python -m app.seed` (users, business data, MERGE graph, sample-document indexing) before uvicorn. | 8000 |
| 2 | `frontend` | `frontend/` | Next.js 14 App Router UI: Chat, Documents, Evaluation, Admin, login. Server components call the backend over the Compose network. | 3000 |
| 3 | `postgres` | `postgres:16-alpine` | System of record: users, documents metadata, conversations/messages, retrieval traces, evaluation runs, business tables (departments, employees, projects, revenue, leave balances). | 5433 → 5432 |
| 4 | `qdrant` | `qdrant/qdrant` | Vector store: chunk text, metadata payload (`allowed_roles`, `security_rank`, `department`, `keywords`, …), and embeddings in collection `enterprise-documents`. | 6333, 6334 |
| 5 | `neo4j` | `neo4j:5-community` | Document-derived relationship graph: Employee/Department/Project/Technology nodes and `REPORTS_TO`, `MANAGES`, `BELONGS_TO`, `WORKS_ON`, `USES`, `DEPENDS_ON` edges with chunk/evidence provenance. Starts empty (no demo seed). | 7474, 7687 |
| 6 | `embedding-service` | `services/embedding-service` | BAAI/bge-small-en-v1.5 (384-d) behind **FastAPI**: `POST /embed`, `GET /health`. | 8001 |
| 7 | `reranker-service` | `services/reranker-service` | BAAI/bge-reranker-base cross-encoder behind **FastAPI**: `POST /rerank`, `GET /health`. | 8002 |
| 8 | `prometheus` | `prom/prometheus` | Scrapes the backend's `/api/v1/metrics` and Qdrant only; no alerting rules are configured. | 9090 |
| 9 | `grafana` | `grafana/grafana` | Prometheus datasource and starter dashboard provisioned from the mounted provisioning tree (provider path and datasource UID fixed; invalid log panel replaced). | 3001 → 3000 |
| 10 | `otel-collector` | `otel/opentelemetry-collector-contrib` | Receives OTLP HTTP traces on `:4318` and exports them with the `debug` exporter (collector logs). No trace UI or storage. | 4318 |

Notes on the topology:

- The **MCP servers are not containers**. They are stdio processes
  (`backend/app/mcp/*_server.py`) launched by an MCP client; they import the
  application container in-process. See [MCP servers](#mcp-servers).
- The **AI services are plain FastAPI apps**, not FastMCP apps. They expose only their
  model endpoints and `/health`; they do not expose `/metrics`.
- `depends_on` uses health conditions for PostgreSQL, Qdrant, Neo4j, **and** the
  embedding and reranker services, so the backend only starts once both models report
  healthy. `frontend` waits for the backend healthcheck (`/api/v1/ready` asserting
  `success: true`), and `grafana` waits for Prometheus. `otel-collector` is waited on
  with `service_started`; it has no healthcheck.
- Every published port is bound to `127.0.0.1`. Images are pinned; PostgreSQL uses
  `scram-sha-256` password auth (no `trust`). This is a single-workstation topology; see
  [Operations](../limitations.md#operations-persistence-and-deployment).

## Module map (`backend/app/`)

| Package | Responsibility |
|---------|----------------|
| `api/` | Thin FastAPI routers: `auth`, `chat`, `documents`, `retrieval`, `sql_routes`, `graph`, `evaluation`, `admin`, `verify`. Error envelope and request middleware live in `main.py`. |
| `agents/` | LangGraph `StateGraph` orchestrator: classify → plan → execute tools → aggregate. Holds no retrieval logic. |
| `retrieval/` | `RetrievalPipeline` (enhancement → embed → strategy → threshold → rerank → top-k → parent lookup → trace) and `strategies.py` (`vector`, `hybrid`, BM25, RRF). |
| `rag/` | Document parsers, recursive token chunker, ingestion service, vector store (Qdrant filter/upsert/scroll), context engineering, prompt builder, query enhancement. |
| `embeddings/` | HTTP client for the embedding service. |
| `reranking/` | HTTP client for the reranker service. |
| `tools/` | Agent tools: `sql_tool.py`, `graph_tool.py`, `calculator.py`, `filesystem.py`, and `llm.py` (`OpenAICompatibleLLM`, configured by `LLM_BASE_URL`/`LLM_API_KEY`/`LLM_MODEL`). |
| `graph/` | Neo4j `GraphClient` (health, `run`, transaction); document extraction (`extraction.py`) and provenance write lifecycle (`ingestion.py`). No demo graph seed. |
| `security/` | JWT creation/verification/revocation, bcrypt, role guards, metadata authorization helpers (`is_chunk_authorized`). |
| `evaluation/` | Dataset loading, benchmark runner, deterministic metrics, trajectory/agent scoring, optional judge, gate logic; dataset in `datasets/retrieval_benchmark.json`. |
| `observability/` | JSON logging with correlation/request IDs, Prometheus metric registry, OTel tracing setup and manual `span()`. |
| `database/` | SQLAlchemy async engine, `init_db()` with `create_all`, business schema DDL. |
| `models/` | SQLAlchemy ORM models and Pydantic request/response/domain schemas. |
| `mcp/` | The four stdio MCP servers, shared container accessor, and `resolve_user`. |
| `services/` | Dependency container: builds LLM, embeddings, vector store, reranker, retrieval, ingestion, tools, agent, evaluation once at startup. |
| `config.py`, `seed.py`, `main.py` | Settings (pydantic-settings), demo seeder, FastAPI app/lifespan. |

A helper script (`backend/scripts/eval_gate.py`) runs the live benchmark/gate and the
recorded-baseline replay. Repo-root `scripts/` contains PowerShell dev helpers.

## Actual request flow

### 1. HTTP entry and middleware

A client sends `POST /api/v1/chat` (JSON) or `POST /api/v1/chat/stream` (SSE) with a
`Authorization: Bearer <access_token>` header. `main.py`'s HTTP middleware:

- takes `x-request-id` from the request or generates a new UUID;
- sets `request_id` and `correlation_id` context variables;
- records `eap_http_requests_total` and `eap_http_request_latency_seconds`;
- appends an access-log entry to the admin ring buffer;
- returns `x-request-id` on the response.

Both chat handlers also generate their own UUID for the message/retrieval trace, which
is the `request_id` returned in the response and stored on the assistant message.

### 2. Authentication and authorization

- `get_current_user` (in `app/security/__init__.py`) decodes the HS256 JWT, checks its
  `jti` against the `revoked_tokens` table, requires `type == "access"`, loads the user,
  and rejects missing/inactive users.
- `require_roles(...)` gates routes. Role checks are route-level; document access is
  enforced separately at retrieval time by Qdrant metadata filters.

### 3. Conversation bookkeeping

`_get_or_create_conversation` resolves a `conversation_id` owned by the user or creates
a new conversation titled from the first 80 characters. User and assistant messages
(with citations and request ID) are persisted after the answer. **Prior messages are
not read by the agent** — this is history storage, not multi-turn memory.

### 4. Classification and planning (LangGraph)

`OrchestrationAgent` is a LangGraph `StateGraph` with four nodes:

```
classify → planner → execute_tools → aggregate → END
```

- `classify`: one LLM completion asking for exactly one of six categories
  (`enterprise_documents`, `structured_data`, `relationship_query`, `calculation`,
  `multi_source`, `general_conversation`). If the LLM call fails, `_heuristic_classify`
  matches keywords; unknown questions default to `enterprise_documents`.
- `planner`: a fixed map from category to tool list (below). For
  `enterprise_documents`, questions containing "file", "upload", "uploaded document",
  or "report i sent" prepend `filesystem`.
- `execute_tools`: runs the planned tools in order and collects results, context, and
  citations. Each tool is tried once and retried once only for transient
  infrastructure/LLM failures.
- `aggregate`: builds the prompt and calls the LLM once via `complete()`.

| Category | Plan |
|----------|------|
| `enterprise_documents` | `["enterprise_rag"]` (or `["filesystem", "enterprise_rag"]` for file-referring questions) |
| `structured_data` | `["sql"]` |
| `relationship_query` | `["graphrag", "enterprise_rag"]` — graph first, document retrieval as fallback |
| `calculation` | `["calculator"]` |
| `multi_source` | `["sql", "enterprise_rag"]` |
| `general_conversation` | `[]` |

**Streaming differs at the final step.** `POST /chat/stream` calls
`agent.run_pipeline()` (classify → plan → execute_tools, *without* the LangGraph
`aggregate` node), emits a `meta` event with `conversation_id`, `request_id`,
`classification`, `tools_used`, and `citations`, then builds the same prompt and
streams the LLM response as `delta` events. It emits `done` after persisting messages.
This keeps async generators out of LangGraph state; both endpoints share the same tool
pipeline.

### 5. Enterprise RAG tool

`RetrievalPipeline.retrieve()` in `app/retrieval/__init__.py`:

1. **Query enhancement (optional).** `QueryEnhancer.enhance()` applies rewrite,
   expansion, multi-query, and HyDE only if their config toggles are on (all off by
   default), degrading to the original query on failures. The result is a list of query
   variants.
2. **Embed.** Each variant is embedded by `embedding-service` (`/embed`).
3. **Strategy.** `vector` or `hybrid` (default). Both go through the security filter:
   - `vector`: Qdrant `query_points` with `Filter(must=[allowed_roles any user.role,
     security_rank ≤ role ceiling, ...caller filters])`.
   - `hybrid`: the same semantic search, plus `fetch_keyword_documents()` — a Qdrant
     scroll over chunks whose `keywords` payload intersects the query tokens, under
     the same filter (limit `top_n`) — ranked by pure-Python BM25, then fused with the
     semantic ranking via weighted RRF (`HYBRID_SEMANTIC_WEIGHT=0.7`,
     `HYBRID_KEYWORD_WEIGHT=0.3`).
4. **Merge/dedupe and threshold.** Candidates from all variants are deduplicated by
   `chunk_id`; `SIMILARITY_THRESHOLD` (default 0.0) is applied if non-zero.
5. **Rerank (optional, on by default).** The top `max(top_n, top_k * 3)` candidates are
   sent to `reranker-service`; remaining candidates follow the reranked ones.
6. **Top-k.** `RETRIEVAL_TOP_K` (default 8) chunks are returned.
7. **Parent lookup.** `parent_ids` for the final chunks are collected, and the agent
   calls `fetch_parent_texts()` before context construction. At this commit the chunker
   creates one child per parent, so this adds no new text — see
   [limitations](../limitations.md#retrieval-and-ranking).
8. **Trace.** A `RetrievalTrace` (strategy, embedding model, filters, threshold,
   rerank info, enhancement stages, candidates, latency) is written to PostgreSQL when
   a DB session is available, and `request_id` is returned for
   `/api/v1/retrieval/explain/{request_id}`.
9. **Context engineering.** `ContextEngineer.build()` drops near-duplicates, takes at
   most `MAX_CHUNKS_IN_CONTEXT` (8), applies parent text when available, trims to
   `MAX_CONTEXT_TOKENS` (4000), and emits `[Source N]` blocks plus citation records.

### 6. SQL tool

`SqlTool.natural_language_query()` asks the LLM for one PostgreSQL `SELECT` against the
schema description, then `validate_sql()` tokenizes and checks it:

- strips whitespace, allows one trailing semicolon, rejects any other `;`, NUL bytes,
  backslash escapes, comments, and dollar-quoted strings;
- requires the first token to be `select` (CTEs/`WITH` are rejected);
- rejects forbidden keywords (DML/DDL, `INTO`, locking, transaction/`WITH`/`SET` etc.)
  and dangerous functions/identifier prefixes (`pg_*`, `lo_*`, `dblink*`, `advisory*`,
  `to_xml*`, plus an explicit function denylist);
- walks `FROM`/`JOIN`/comma table references at every nesting level and requires each
  table to be one of `departments`, `employees`, `projects`, `revenue`,
  `leave_balances` (optionally `public.`-qualified); application/auth tables and system
  catalogs are denied;
- appends `LIMIT 200` when absent, or replaces a `LIMIT` value greater than 200 (or
  `ALL`) with 200; `OFFSET` must be an integer literal.

Then the query executes on the application database session and `fetchmany(200)` caps
the rows returned. This is a **lexical tokenizer + allowlist guard**, not a full SQL
parser or a database-enforced read-only role; there is no `statement_timeout`.
`discover_schema` is restricted to the same allowlist. Raw SQL via
`POST /api/v1/sql/query` is **Administrator-only**; natural-language SQL remains
available to any authenticated user. See
[limitations](../limitations.md#security-boundaries).

### 7. GraphRAG tool

`GraphRAGTool.search(question, user)` does **not** let the LLM write Cypher. The LLM
only returns a validated JSON plan: allowed relationship type(s), the named entity, and
a direction (`incoming`, `outgoing`, or `both`). `build_relationship_query()` then
builds a fixed parameterised Cypher template that always applies
`$role IN r.allowed_roles AND r.security_rank <= $max_rank` and `LIMIT 25`; the entity
name/role/rank are bound parameters. Edges without ACL properties fail closed for
natural-language lookup.

`GraphRAGTool.execute(cypher, user)` is the Administrator-only raw path in both REST
and MCP. `validate_cypher()` remains a regex guard for that admin path: it strips a
trailing semicolon, requires `match`/`with`/`return`, and rejects
`create`/`merge`/`delete`/`set`/`remove`/`drop`; it does not enforce `LIMIT`. See
[limitations](../limitations.md#security-boundaries) and [GraphRAG](../graphrag.md).

**Document-derived graph only.** Neo4j starts empty; there is no hardcoded demo
graph seed. With `GRAPH_EXTRACTION_ENABLED=true`, upload/reindex runs
`GraphExtractor` once per chunk over a fixed Employee/Department/Project/Technology
ontology, validates verbatim evidence and endpoint types, and writes edges with
`source_document_id`, `source_chunk_id`, `evidence`, and extraction metadata in one
Neo4j transaction (old derived edges for the document are replaced). Document
deletion removes its derived edges first. Details, demo corpus, evaluation scripts,
and limitations: [docs/graphrag.md](../graphrag.md).

### 8. Calculator and filesystem tools

- `calculator` uses `safe_eval` on the question text for arithmetic expressions.
- `filesystem` lists filenames under `UPLOAD_DIR` (`list_files`); the agent path adds
  "Uploaded files: …" to the tool results. It does **not** read file contents in the
  agent path. `read_file` is exposed only by the MCP filesystem server. `_resolve`
  uses `Path.resolve` + `Path.is_relative_to(root)`, rejecting `..` and sibling-prefix
  paths.

### 9. Answer synthesis

`build_prompt()` produces a system prompt (role, rules, hallucination/citation policy)
and a user prompt containing the question, the assembled `[Source N]` context, and
supplementary tool results formatted as sections. The LLM call goes through
`OpenAICompatibleLLM` to `LLM_BASE_URL` + `/chat/completions`, using `LLM_API_KEY` and
`LLM_MODEL`; all three are required for LLM-backed features and there is no default
vendor, URL, or model. Missing configuration raises an `LLMError` naming the unset
variables. Non-streaming returns a single string; streaming yields deltas (usage-only
frames from gateways are tolerated). Citations are `Citation` objects with document ID,
chunk ID, title, source, section, page, and excerpt.

### 10. Persistence

- `messages` rows: role, content, citations JSON, request ID.
- `conversations.updated_at` is bumped.
- `retrieval_traces` row from the retrieval pipeline.
- `evaluation_runs` rows when an evaluation is triggered; `audit`/revocation rows for
  auth operations.

## Data stores and authorization

| Store | Data | Access pattern |
|-------|------|----------------|
| PostgreSQL | users, documents metadata, conversations/messages, retrieval traces, evaluation runs, business tables | SQLAlchemy async; app user `eap` by default |
| Qdrant | chunk text, keywords, metadata payload, vectors | `enterprise-documents` collection; every retrieval query includes the security filter |
| Neo4j | Employee/Department/Project/Technology graph | ACL-scoped template lookup (LLM plans; backend builds Cypher); raw Cypher Administrator-only; document-derived edges with provenance/ACL; graph starts empty |
| File system (`UPLOAD_DIR`) | original uploaded bytes, `<document_id>.<ext>` | shared upload root; read by reindex and the filesystem/MCP tools |

**Document authorization** happens in `VectorStore._security_filter`: a Qdrant `must`
filter requires the user's role in `allowed_roles` and `security_rank <=
MAX_LEVEL_BY_ROLE[role]`, plus caller-supplied metadata filters (which can only add
conditions). The same filter is used for the semantic query and the keyword fetch, so
unauthorized chunks never enter candidate lists or the prompt. Document list/get
endpoints (`_can_view_document`) apply the same two conditions, so metadata cannot leak
to a role that could not retrieve the chunks; an empty `allowed_roles` list matches no
role (fail-closed), and Administrator must also be listed to see a document. The
general helper `is_chunk_authorized` still contains an Administrator break-glass branch
for non-Qdrant callers, but the retrieval filter and metadata endpoints do not use it.
Natural-language GraphRAG applies the same `allowed_roles` + `security_rank` predicates to
derived relationships through the validated template (Administrator must be listed too;
raw Cypher is a separate Administrator break-glass path). SQL result rows are not
role-scoped.

## MCP servers

`backend/app/mcp/` contains four stdio MCP servers built with the MCP Python SDK's
`FastMCP`. They run inside the MCP client's process tree and obtain the shared
application container via `get_container()` in `app/mcp/common_container.py`; they do
**not** call the backend's REST API. They use the same `SqlTool`, `GraphRAGTool`,
`RetrievalPipeline`, and `FilesystemTool` as the API.

| Server | Tools | Identity handling |
|--------|-------|-------------------|
| `enterprise_rag_server.py` | `search_documents(query, top_k=8, user_email="")` | `resolve_user(user_email)` supplies the `UserProfile` for Qdrant filters |
| `sql_server.py` | `ask_business_data(question, user_email="")`, `run_read_only_sql(sql, user_email="")`, `discover_schema()` | `resolve_user`; raw SQL requires the resolved role to be Administrator |
| `graph_server.py` | `search_relationships(query, user_email="")`, `run_read_only_cypher(cypher, user_email="")` | `resolve_user` supplies the `UserProfile`; natural-language search uses ACL templates; raw Cypher requires the resolved role to be Administrator |
| `filesystem_server.py` | `list_files(subdir=".")`, `read_file(path, max_chars=4000)` | no user identity; shared upload root |

**Identity model:** the caller *supplies* `user_email`; the server looks the email up
in the platform database and builds a `UserProfile`. If the email is missing, unknown,
or inactive, the call proceeds with a fallback Employee profile (`mcp@internal`). There
is no Bearer-token check on MCP. This is a trusted-local-integration model, not
authentication. Run a server from `backend/` with the same environment as the API:
`python -m app.mcp.enterprise_rag_server`.

## AI services

The embedding and reranker services are separate FastAPI containers so that swapping or
scaling a model does not change the backend. Both load their model in the FastAPI
lifespan (CPU by default; `EMBEDDING_DEVICE`/`RERANKER_DEVICE` can be set), expose
`/health`, and return scores/vectors over JSON.

- `embedding-service` (`:8001`): `POST /embed` with `{"texts": [...]}` → normalized
  vectors, model name, dimension. The backend's startup compares the reported dimension
  with `EMBEDDING_DIMENSION` and logs a mismatch (it does not abort the process); see
  [limitations](../limitations.md#operations-persistence-and-deployment).
- `reranker-service` (`:8002`): `POST /rerank` with `{"query", "candidates"}` → sorted
  `{index, score}` list.

The chat LLM is not a local container: it is any OpenAI-compatible chat-completions
endpoint, selected entirely by configuration. `LLM_BASE_URL`, `LLM_API_KEY`, and
`LLM_MODEL` are all required for LLM-backed features — the application ships no default
provider, URL, or model. `OpenAICompatibleLLM` appends `/chat/completions`, sends a
Bearer key, and retries transient 429 responses using provider hints (`Retry-After`,
`x-ratelimit-reset-tokens`) or a bounded backoff; a detected daily-cap response fails
fast with an `LLMError` rather than looping. The optional evaluation judge shares the
endpoint and key: `EVAL_JUDGE_ENABLED` turns it on and `EVAL_JUDGE_MODEL` optionally
overrides the model id (defaults to `LLM_MODEL`). No quota or rate-limit plan is
assumed.

## Evaluation architecture

`EvaluationService.run()` loads the 57-question dataset
(`app/evaluation/datasets/retrieval_benchmark.json`, 49 answerable + 8 unanswerable, 8
seeded documents) and runs a benchmark pass: classify/plan trajectory scoring,
retrieval (with the configured strategy), answer generation, and deterministic metric
computation. Results are stored in PostgreSQL (`evaluation_runs`) with the config
snapshot — including `generation_model` and `generation_base_url`, reranker/embedding
settings, and the optional judge model (defaulting to `LLM_MODEL`) — plus the config
fingerprint, dataset hash, per-question details, and latency.

The gate (`backend/scripts/eval_gate.py`) compares metrics against
`backend/tests/evaluation/baseline.json` with per-metric tolerances and a config-hash
match. CI runs deterministic unit tests and a **recorded-baseline replay**
(`--metrics-file tests/evaluation/baseline.json --check-only`), not a live benchmark.
The committed baseline was re-recorded on 2026-12-17 with `--repeats 2` on the
configured stack after the metric/context-alignment and provider-neutral config
changes; a run on a different endpoint, model, dataset, or retrieval configuration is
expected to fail the config check until the baseline is re-recorded there. See
[`docs/evaluation/README.md`](../evaluation/README.md) for gate policy and baseline
provenance.

## Observability in the architecture

- **Logs** are JSON on stdout from `app/observability/logging.py`; a `LogTap` handler
  attached to the backend logger mirrors application log records (and request access
  lines) into the in-memory `RECENT_LOGS` deque served at `/admin/logs`.
- **Metrics** are defined in `app/observability/metrics.py` and exposed at
  `/api/v1/metrics`; Prometheus scrapes only the backend and Qdrant.
- **Traces** are initialized by `setup_tracing(app)` at startup. Manual `span()` calls
  wrap retrieval queries, rerank, and prompt building. OTLP HTTP export goes to
  `OTEL_EXPORTER_OTLP_ENDPOINT` (Compose sets `http://otel-collector:4318`), whose
  pipeline exports to the collector's own debug log. There is no trace UI or span
  storage.
- **Grafana** provisions the Prometheus datasource (stable `prometheus` UID) and the
  starter dashboard from the mounted provisioning tree; the log panel was replaced with
  a metrics-backed panel. There is no alerting configuration.
- **Gaps:** model services expose no `/metrics`; PostgreSQL/Neo4j scrape targets were
  removed because no exporter/listener is included; the backend's OTel FastAPI
  auto-instrumentation is optional and not installed by the pinned requirements, so
  only manual spans are recorded (the backend logs a warning at startup). See
  [limitations](../limitations.md#observability).

## Diagrams

All **32** Mermaid sources live under [`docs/architecture/diagrams/`](./diagrams/).
They are design aids that reflect this architecture; where a diagram simplifies the
flow (for example, showing a "typical" hybrid request), the text above and the code
remain authoritative.

All 32 diagrams were compiled successfully with
`@mermaid-js/mermaid-cli@11.4.2` on 2027-01-02. Re-run after editing, for example:

```powershell
npx --yes @mermaid-js/mermaid-cli@11.4.2 -i docs/architecture/diagrams/graphrag-workflow.mmd -o out.svg
```

| # | Diagram | File |
|---|---------|------|
| 1 | Overall System Architecture | [overall-system-architecture.mmd](./diagrams/overall-system-architecture.mmd) |
| 2 | Backend Architecture (modules) | [backend-architecture.mmd](./diagrams/backend-architecture.mmd) |
| 3 | Docker Topology | [docker-architecture.mmd](./diagrams/docker-architecture.mmd) |
| 4 | Docker Compose Service Graph | [docker-compose.mmd](./diagrams/docker-compose.mmd) |
| 5 | Deployment Architecture | [deployment-architecture.mmd](./diagrams/deployment-architecture.mmd) |
| 6 | Document Ingestion Pipeline | [document-ingestion-pipeline.mmd](./diagrams/document-ingestion-pipeline.mmd) |
| 7 | Recursive Chunking Pipeline | [chunking-pipeline.mmd](./diagrams/chunking-pipeline.mmd) |
| 8 | Embedding Pipeline | [embedding-pipeline.mmd](./diagrams/embedding-pipeline.mmd) |
| 9 | Retrieval Pipeline | [retrieval-pipeline.mmd](./diagrams/retrieval-pipeline.mmd) |
| 10 | Retrieval Enhancement Pipeline | [enhancement-pipeline.mmd](./diagrams/enhancement-pipeline.mmd) |
| 11 | Hybrid Search | [hybrid-search.mmd](./diagrams/hybrid-search.mmd) |
| 12 | Parent–Child Retrieval | [parent-child-retrieval.mmd](./diagrams/parent-child-retrieval.mmd) |
| 13 | Reranking Pipeline | [reranking-pipeline.mmd](./diagrams/reranking-pipeline.mmd) |
| 14 | Context Engineering | [context-engineering.mmd](./diagrams/context-engineering.mmd) |
| 15 | Prompt Builder | [prompt-builder.mmd](./diagrams/prompt-builder.mmd) |
| 16 | LangGraph Workflow | [langgraph-workflow.mmd](./diagrams/langgraph-workflow.mmd) |
| 17 | Tool Routing | [tool-routing.mmd](./diagrams/tool-routing.mmd) |
| 18 | SQL Tool | [sql-tool.mmd](./diagrams/sql-tool.mmd) |
| 19 | GraphRAG Workflow | [graphrag-workflow.mmd](./diagrams/graphrag-workflow.mmd) |
| 20 | Neo4j Schema | [neo4j-schema.mmd](./diagrams/neo4j-schema.mmd) |
| 21 | MCP Architecture | [mcp-architecture.mmd](./diagrams/mcp-architecture.mmd) |
| 22 | Authentication Flow | [authn-flow.mmd](./diagrams/authn-flow.mmd) |
| 23 | Authorization Flow (RBAC) | [rbac-flow.mmd](./diagrams/rbac-flow.mmd) |
| 24 | Request Sequence | [request-sequence.mmd](./diagrams/request-sequence.mmd) |
| 25 | Chat Request Lifecycle | [chat-lifecycle.mmd](./diagrams/chat-lifecycle.mmd) |
| 26 | Document Lifecycle | [document-lifecycle.mmd](./diagrams/document-lifecycle.mmd) |
| 27 | Evaluation Pipeline | [evaluation-pipeline.mmd](./diagrams/evaluation-pipeline.mmd) |
| 28 | Observability Pipeline | [observability-pipeline.mmd](./diagrams/observability-pipeline.mmd) |
| 29 | Logging Flow | [logging-flow.mmd](./diagrams/logging-flow.mmd) |
| 30 | Metrics Collection | [metrics-collection.mmd](./diagrams/metrics-collection.mmd) |
| 31 | OpenTelemetry Flow | [otel-collector-flow.mmd](./diagrams/otel-collector-flow.mmd) |
| 32 | End-to-End Request Flow | [end-to-end.mmd](./diagrams/end-to-end.mmd) |

The frontend surface (login, chat, documents, evaluation, admin) is covered inside the
overall, backend, and end-to-end diagrams rather than in a separate frontend diagram.

## Why diagrams matter

Diagrams make the system legible for reviewers, newcomers, and interviewers: every
boundary, data flow, and stage should be visible and traceable to source files. They
are kept alongside the code so a change to the request flow or the container topology
is a one-file documentation change. If a diagram and the implementation disagree, fix
the diagram or note the deviation in
[`implementation-notes.md`](../development/implementation-notes.md) — the code wins.
