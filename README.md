<!-- eslint-disable -->
<div align="center">

# Enterprise AI Platform

**A reference architecture for retrieval-augmented search, structured-data queries,
relationship reasoning, and cited answer synthesis — with a LangGraph orchestrator,
an evaluation harness, and a full-stack Next.js UI.**

[![Status](https://img.shields.io/badge/status-reference%20architecture%20%C2%B7%20not%20production--hardened-orange)](./docs/limitations.md)
[![Framework](https://img.shields.io/badge/framework-FastAPI-009688)](https://fastapi.tiangolo.com)
[![Backend](https://img.shields.io/badge/backend-Python_3.11%2B-3776AB?logo=python)](https://www.python.org/)
[![Agent Orchestration](https://img.shields.io/badge/agent-LangGraph-ff6d5a)](https://www.langchain.com/langgraph)
[![Vector DB](https://img.shields.io/badge/vector_db-Qdrant-6933ff)](https://qdrant.tech)
[![Graph DB](https://img.shields.io/badge/graph_db-Neo4j-blue)](https://neo4j.com)
[![RDBMS](https://img.shields.io/badge/rdbms-PostgreSQL-316192?logo=postgresql)](https://www.postgresql.org)
[![LLM](https://img.shields.io/badge/LLM-OpenAI--compatible%20endpoint-fb6b24)](#environment-variables)
[![Frontend](https://img.shields.io/badge/frontend-Next.js_14-black?logo=next.js)](https://nextjs.org)
[![MCP](https://img.shields.io/badge/tooling-MCP_SDK-6366f1)](https://github.com/modelcontextprotocol/python-sdk)
[![Tests](https://img.shields.io/badge/tests-398%20non--live-brightgreen)](./.github/workflows/backend-ci.yml)
[![Benchmark](https://img.shields.io/badge/benchmark-57%20questions-blue)](./docs/evaluation/README.md)
[![Containers](https://img.shields.io/badge/containers-10%20(Docker%20Compose)-blue)](./docker-compose.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-yellow)](#license)

<br />

[Documentation](./docs/README.md) · [Quickstart](#quickstart) · [Architecture](./docs/architecture/README.md)
· [Evaluation](./docs/evaluation/README.md) · [Limitations](./docs/limitations.md)

</div>

---

> **Status:** reference architecture and portfolio project — **not production-hardened**.
> The implementation is real and tested end to end, but it is scoped as a learning and
> review artifact: security boundaries are best-effort, operations are single-workstation,
> and several capabilities are deliberately partial. Read
> [`docs/limitations.md`](./docs/limitations.md) before drawing production conclusions;
> this README describes the state of the code at this commit, not a roadmap promise.

## Table of Contents

- [Overview](#overview)
- [Status at a glance](#status-at-a-glance)
- [Why this project exists](#why-this-project-exists)
- [What is implemented](#what-is-implemented)
- [Architecture overview](#architecture-overview)
- [How a request is answered](#how-a-request-is-answered)
- [Technology stack](#technology-stack)
- [Repository structure](#repository-structure)
- [Quickstart](#quickstart)
- [Local development](#local-development)
- [Environment variables](#environment-variables)
- [Example questions](#example-questions)
- [Evaluation](#evaluation)
- [Testing](#testing)
- [Observability](#observability)
- [Security model](#security-model)
- [MCP support](#mcp-support)
- [Limitations and non-goals](#limitations-and-non-goals)
- [Roadmap](#roadmap)
- [Contributing](#contributing)
- [License](#license)
- [Acknowledgements](#acknowledgements)

---

## Overview

Enterprise AI Platform is a **reference architecture** that connects the pieces a
retrieval-augmented enterprise assistant needs — ingestion, hybrid retrieval,
reranking, structured and graph queries, tool routing, evaluation, and a UI — and keeps
each piece explainable. It is built to show *why* each layer exists and how the layers
fit together, not to be dropped into production unchanged.

| Capability | What it does |
|------------|--------------|
| **Enterprise RAG** | Ingests PDF / DOCX / Markdown / TXT, chunks by tokens, embeds with BGE in an isolated service, searches Qdrant (vector, or vector + BM25 hybrid), optionally reranks with a cross-encoder, and streams cited answers over SSE |
| **Structured data** | Turns a natural-language question into a single `SELECT`, validates it with a tokenizer + business-table allowlist and a 200-row `LIMIT` clamp, and runs it against PostgreSQL; raw SQL is Administrator-only |
| **GraphRAG** | Natural-language relationship lookup is ACL-scoped through validated single-hop templates (the LLM plans; the backend builds Cypher with document role/security predicates). Raw Cypher is Administrator-only. The graph starts empty; with `GRAPH_EXTRACTION_ENABLED=true`, upload/reindex extracts ontology-constrained entities/relationships with document/chunk/evidence provenance and ACL properties ([details](./docs/graphrag.md)) |
| **Agent orchestration** | A LangGraph state machine classifies each question and plans the minimum tool set for that category |
| **MCP servers** | Four Model Context Protocol stdio servers expose RAG, SQL, Graph, and Filesystem tools as local integrations |
| **Evaluation** | A 57-question benchmark with document- and chunk-level retrieval metrics, deterministic answer/abstention metrics, and agent-decision scoring |
| **Full-stack UI** | Next.js 14 App Router pages for Chat, Documents, Evaluation, and Admin (health, collections, users, logs) |

## Status at a glance

| Area | Current state (at this commit) |
|------|--------------------------------|
| **Framing** | Reference architecture / portfolio project. Not production-hardened; see [limitations](./docs/limitations.md). |
| **Benchmark** | 57 hand-checked questions (49 answerable, 8 unanswerable) over 8 seeded documents; dataset v2. The committed baseline was re-recorded on 2026-12-17 with `--repeats 2` on the configured stack, after the metric/alignment and provider-neutral config changes (see [Evaluation](#evaluation)). |
| **Expanded eval** | Separate `expanded-v1` suite: 24 docs / 43 chunks / 129 questions; two-pass mean: answer correctness 0.9801, claim faithfulness 0.8909, Recall@8 1.000 (saturated), refusal correctness 1.000. Includes candidate-depth ablations (top_n 8/10/50) and a retriever-only cross-document hard subset (24 questions, 2 gold docs each; Recall@8 0.979 under top_n=8). Not part of the committed gate; [details](./docs/evaluation/expanded_benchmark.md). |
| **Expanded v2** | Distractor-hardened retrieval suite: 52 docs / 68 chunks / 165 questions (28 near-duplicate distractors, 36 multi-document questions). Retrieval-only default (hybrid + rerank): Recall@8 **0.9866** (no longer saturated), MRR 0.7086; vector+rerank 0.9888; hybrid no-rerank 0.7640. One answer pass completed with 0 generation failures after retrying the 18 rate-limited questions: answer correctness 0.7904, claim faithfulness 0.8720. Retrieval-only primary result above. [details](./docs/evaluation/expanded_benchmark_v2.md). |
| **Tests** | 398 non-live tests: **338 unit** + **60 integration/e2e**. Plus **5 live-infrastructure tests**, deselected by default (`pytest.ini`) because they need the Docker stack. |
| **CI** | Backend CI runs the 398 non-live tests on Python 3.11, 3.12, and 3.13. Eval Quality Gate runs deterministic metric/planner unit tests and replays the **recorded** baseline. Frontend CI runs `tsc`, lint, and a production build. **CI does not run the live LLM benchmark.** |
| **Retrieval** | Supported strategies: `hybrid` (default) and `vector`. BM25 exists as the lexical half of hybrid, not as a standalone strategy. Query enhancement is off by default; reranking is on by default. |
| **Conversation** | Messages are persisted, listed, and deletable. Prior turns are **not** sent to the model — there is no multi-turn conversation memory. |
| **Admin** | Health/status, collections, logs, and user management (list, create, edit, reset password), with CRUD errors surfaced in the UI modals. Not read-only; no delete-user endpoint. |
| **MCP** | stdio servers; identity is **caller-supplied** via `user_email`, not authenticated with Bearer tokens. |
| **Security posture** | JWT access + rotating refresh tokens, revocation of both on logout, Qdrant ACL mirrored by document metadata endpoints, tokenizer/allowlist SQL guard, `is_relative_to` filesystem sandbox. Still demonstration-grade: MCP identity is asserted, SQL result rows are not role-scoped, natural-language GraphRAG is ACL-scoped by templates, no rate limiting or password-reset revocation. |
| **Demo data** | Seeder creates users/business rows and indexes the 8 sample documents into Qdrant when infra is reachable (idempotent; re-run to fill missing vectors). It does not seed Neo4j; the graph is populated only by opt-in document extraction ([GraphRAG](./docs/graphrag.md)). |
| **Observability** | Partial by design: JSON logs (mirrored into the admin ring buffer), Prometheus scraping the backend and Qdrant, provisioned Grafana dashboard, manual OTLP spans to a collector using the `debug` exporter. No trace UI or span storage; AI services emit no metrics. |
| **Deployment** | 10 Docker Compose containers for local/demo use; published ports bound to `127.0.0.1`, PostgreSQL uses `scram-sha-256`, images pinned, health-gated startup. No Kubernetes/Helm path, no migrations tool, no frontend test suite. |

## Why this project exists

Most enterprise-AI demos stop at a prompt and a chat box. Real systems are
*architectures* — modular, observable, secure, and testable — and the interesting work
is in the boundaries between those qualities. This repository is a working artifact of
the decisions laid out in [`specs/`](./specs/):

- [Software Architecture Document](./specs/software-architecture-document.md)
- [Software Requirements Specification](./specs/software-requirements-specification.md)
- [API Specification](./specs/api-specification.md)
- [Coding Standards](./specs/coding-standards.md)
- [Technology Decisions](./specs/technology-decisions.md)

Where the code intentionally departs from a spec, the reason is recorded in
[`docs/development/implementation-notes.md`](./docs/development/implementation-notes.md).
Known gaps are collected in [`docs/limitations.md`](./docs/limitations.md).

## What is implemented

- JWT authentication (access + refresh) with bcrypt password hashing and role-based
  access control: `Administrator`, `HR`, `Finance`, `Engineering`, `Employee`;
  refresh tokens rotate on use (old `jti` consumed, reuse rejected) and logout revokes
  the access token plus any refresh token supplied (the Next.js logout route sends both)
- Document upload and ingestion for PDF, DOCX, Markdown, and TXT, with extension/size
  validation, SHA-256 checksums, and unique document IDs; list, fetch, delete, and
  in-place reindex (staging-ID swap, version bump on success) endpoints
- Recursive token chunking (configurable size/overlap) with section/page metadata and
  a `parent_id` on each chunk
- Two retrieval strategies: `vector` and `hybrid` (Qdrant semantic search + pure-Python
  BM25 over payload keywords, fused with weighted Reciprocal Rank Fusion)
- Optional query enhancement pipeline — rewrite, expansion, multi-query, and HyDE — each
  independently toggleable and **off by default**
- BGE-small-en-v1.5 embeddings and BGE-reranker-base cross-encoder reranking, each in
  its own FastAPI service; the reranker can be disabled by configuration
- Provider-neutral LLM access through `OpenAICompatibleLLM`: any OpenAI-compatible
  `/chat/completions` endpoint configured with `LLM_BASE_URL`, `LLM_API_KEY`, and
  `LLM_MODEL` (all required for LLM-backed features; no vendor or model default).
  Evaluation snapshots record the generation model and base URL; the optional judge
  model defaults to `LLM_MODEL`
- Metadata authorization at the Qdrant filter layer: `allowed_roles` and a
  `security_rank` ceiling derived from the caller's role are applied before ranking;
  document list/get metadata endpoints enforce the same ACL, and an empty
  `allowed_roles` list fails closed
- Context engineering with near-duplicate removal, token/chunk limits, and `[Source N]`
  citation metadata; deterministic prompt builder
- LangGraph agent: classify → plan → execute tools → aggregate (non-streaming); the
  streaming path runs classify → plan → tools and then streams the answer directly
- Tools: Enterprise RAG, SQL (NL→tokenizer/allowlist-validated SELECT), GraphRAG
  (NL→validated single-hop plan + ACL-scoped template; raw Cypher Administrator-only),
  calculator, and a filesystem tool that lists uploaded filenames
- Persisted conversation history (list, read, delete) — storage and viewing only, not
  model memory
- Evaluation suite with a 57-question dataset, deterministic metrics, per-question
  details, config snapshots, and a baseline gate script
- Structured JSON logs with correlation IDs (mirrored into the admin buffer), Prometheus
  metrics scraped from the backend and Qdrant, a provisioned Grafana dashboard, and
  manual OpenTelemetry spans to a debug collector (partial wiring — see
  [Observability](#observability))
- Four MCP stdio servers: Enterprise RAG, SQL, Graph, Filesystem
- Admin console: component status, Qdrant collections, recent logs (in-memory ring
  buffer), and user management
- Next.js 14 frontend: login, Chat (history, streamed answer, cited/retrieved sources),
  Documents, Evaluation, Admin; streamed chat can refresh/replay once on a 401, has
  Stop/cancel, and shows sources in a mobile overlay

Not implemented (among others): multi-tenancy, conversation memory, standalone keyword
retrieval, Kubernetes/Helm deployment, database migrations, frontend tests, rate
limiting, password-reset token revocation. The full list is in
[`docs/limitations.md`](./docs/limitations.md).

## Architecture overview

The platform is intentionally split into small services rather than one runtime. Ten
containers come up with `docker compose up -d`: backend, frontend, three datastores,
two model services, and three observability containers.

```mermaid
flowchart TB
    subgraph Clients["Clients"]
        UI["Next.js 14 UI<br/>Chat · Documents · Evaluation · Admin"]
        API["Any JWT client<br/>curl · tests · MCP stdio servers"]
    end

    subgraph Backend["backend (FastAPI + LangGraph)"]
        AUTH["Auth & RBAC"]
        AGENT["Agent<br/>classify → plan → tools → aggregate"]
        RET["Retrieval pipeline"]
        CTX["Context engineering<br/>+ prompt builder"]
        TOOLS["SQL · GraphRAG · Calculator · Filesystem"]
    end

    subgraph AI["AI services (FastAPI)"]
        EMB["embedding-service<br/>BGE-small-en-v1.5 :8001"]
        RR["reranker-service<br/>BGE-reranker-base :8002"]
    end

    subgraph Data["Datastores"]
        PG[("PostgreSQL 16<br/>users, documents, business data,<br/>conversations, eval runs")]
        QD[("Qdrant<br/>chunks + vectors")]
        NJ[("Neo4j 5 Community<br/>document graph")]
    end

    LLM["OpenAI-compatible chat endpoint<br/>LLM_BASE_URL + LLM_MODEL"]
    OBS["Prometheus :9090 → Grafana :3001<br/>OTLP collector :4318"]

    UI --> AUTH
    API --> AUTH
    AUTH --> AGENT
    AGENT --> RET
    AGENT --> TOOLS
    RET --> EMB
    RET --> RR
    RET --> QD
    RET --> CTX
    CTX --> LLM
    AGENT --> LLM
    TOOLS --> PG
    TOOLS --> NJ
    AGENT --> PG
    Backend -.-> OBS
```

For the full topology, container table, request walkthrough, and the index of all 32
Mermaid diagrams, see [`docs/architecture/README.md`](./docs/architecture/README.md).

## How a request is answered

1. **HTTP entry.** A client calls `POST /api/v1/chat` (JSON) or
   `POST /api/v1/chat/stream` (SSE) with a JWT. Middleware assigns/propagates a
   request ID, records HTTP metrics, and returns it as `x-request-id`.
2. **Authentication and authorization.** The JWT is decoded, its `jti` checked against
   the revocation table, and the active user loaded. Route guards enforce roles where
   required (`/admin/*`, `/verify/*`, and others).
3. **Conversation bookkeeping.** The conversation is resolved (or created) and the user
   and assistant messages are persisted after the answer is produced. Prior messages
   are not injected into the prompt.
4. **Classify.** The agent asks the LLM for exactly one category:
   `enterprise_documents`, `structured_data`, `relationship_query`, `calculation`,
   `multi_source`, or `general_conversation`. A keyword heuristic is the fallback.
5. **Plan.** The category maps to a fixed minimal tool set:

   | Category | Planned tools |
   |----------|---------------|
   | `enterprise_documents` | `enterprise_rag` (plus `filesystem` first when the question mentions a file/upload) |
   | `structured_data` | `sql` |
   | `relationship_query` | `graphrag` + `enterprise_rag` |
   | `calculation` | `calculator` |
   | `multi_source` | `sql` + `enterprise_rag` |
   | `general_conversation` | none |

6. **Execute tools.** Each tool runs once; transient infrastructure/LLM failures are
   retried once. Deterministic validation failures fail immediately.
   - **Enterprise RAG:** optional query enhancement → embed → chosen strategy →
     similarity threshold → optional rerank → `top_k` chunks → parent-text lookup →
     context engineering. Hybrid combines Qdrant semantic hits and BM25 over keyword
     payloads with RRF. Metadata filters are applied inside both Qdrant queries.
   - **SQL:** LLM generates one `SELECT`; a tokenizer-based guard requires a single
     `SELECT` (CTEs/`WITH` are rejected), restricts table references to the five
     business tables in `public` (`departments`, `employees`, `projects`, `revenue`,
     `leave_balances`), rejects application/auth tables, comments, multiple statements,
     write/DDL/locking constructs, `INTO`, and dangerous functions, and clamps `LIMIT`
     to 200 (appends it when absent, replaces larger values or `ALL`). Raw SQL through
     the REST API requires Administrator; natural-language SQL remains available to any
     authenticated user. This is a lexical guard, not a full SQL parser or a
     database-enforced read-only role.
   - **GraphRAG:** natural-language lookup is ACL-scoped. The LLM only plans a
     single-hop lookup (allowed relationship types, a named entity, direction); the
     backend runs a fixed parameterised Cypher template that always applies
     `$role IN r.allowed_roles AND r.security_rank <= $max_rank` and enforces `LIMIT 25`.
     Edges without ACL properties are hidden. Raw Cypher is Administrator-only (REST + MCP)
     through a regex read-only guard. The graph starts empty (no demo graph seed).
     With `GRAPH_EXTRACTION_ENABLED=true`, upload/reindex extracts a fixed ontology
     of entities/relationships from each chunk (verbatim-evidence validated, provenance
     and document ACL properties on every edge, transactional replace, delete cleanup);
     see [docs/graphrag.md](./docs/graphrag.md). Without that flag, uploads only populate
     Postgres/Qdrant and never touch Neo4j.
   - **Calculator:** a restricted arithmetic evaluator.
   - **Filesystem:** lists uploaded filenames under the upload root; it does not read
     file bodies in the agent path (the MCP filesystem server exposes `read_file`).
     Path resolution uses `Path.is_relative_to`, so sibling-prefix paths are rejected.
7. **Answer.** The prompt builder combines the system prompt, `[Source N]` context,
   supplementary tool results, and the question. The non-streaming path ends in the
   graph's `aggregate` node and calls `complete()`; the streaming path bypasses that
   node and streams tokens directly to the client. SSE events: `meta`, `delta`,
   `error`, `done`.
8. **Persist and trace.** Messages and citations are stored; the retrieval pipeline
   stores a `RetrievalTrace` keyed by request ID for
   `GET /api/v1/retrieval/explain/{request_id}`.

Not every diagram or spec describes the exact current control flow; the code above is
the source of truth. Deliberate deviations are listed in
[`docs/development/implementation-notes.md`](./docs/development/implementation-notes.md).

## Technology stack

| Layer | Technology |
|-------|-----------|
| Backend | FastAPI 0.115, Python 3.11+ (CI matrix 3.11–3.13), SQLAlchemy 2 (async), Pydantic v2 |
| Agent | LangGraph 0.2 (`StateGraph`) |
| LLM | Any OpenAI-compatible chat-completions endpoint, configured by `LLM_BASE_URL`, `LLM_API_KEY`, and `LLM_MODEL` (all required for LLM-backed features; no vendor or model default) |
| Embeddings | `BAAI/bge-small-en-v1.5` (384-d), served by a FastAPI `embedding-service` |
| Reranker | `BAAI/bge-reranker-base`, served by a FastAPI `reranker-service` |
| Vector DB | Qdrant |
| Relational DB | PostgreSQL 16 |
| Graph DB | Neo4j 5 Community |
| Frontend | Next.js 14 (App Router), React 18, TypeScript, Tailwind CSS, react-markdown + remark-gfm |
| MCP | MCP Python SDK (`FastMCP`) for the four stdio servers only |
| Observability | Structured JSON logs, Prometheus client, OpenTelemetry SDK/OTLP exporter, Prometheus + Grafana + OTel collector containers |
| Containerization | Docker, Docker Compose |
| Tests | pytest, pytest-asyncio; frontend verified by type-check/lint/build only |

## Repository structure

```
enterprise-ai-platform/
├── backend/
│   ├── app/            # FastAPI app, LangGraph agent, retrieval, RAG, tools, MCP, evaluation
│   ├── scripts/        # eval_gate.py (live gate + recorded-baseline replay)
│   ├── tests/          # unit, integration, e2e; evaluation/ holds baseline.json
│   ├── requirements.txt
│   └── requirements-dev.txt
├── frontend/           # Next.js App Router UI (chat, documents, evaluation, admin)
├── services/           # embedding-service, reranker-service (FastAPI)
├── observability/      # prometheus config, grafana provisioning, otel collector config
├── scripts/            # dev-up / dev-down helpers (PowerShell)
├── docs/               # documentation suite — start at docs/README.md
├── specs/              # engineering specifications (requirements, SAD, API, decisions)
├── .github/            # workflows, issue/PR templates, community docs
├── docker-compose.yml
├── .env.example
└── README.md
```

## Quickstart

### Prerequisites

- Docker Desktop / Docker Engine with Compose v2
- Python 3.11+ (for running the backend or tests outside Docker; CI covers 3.11–3.13)
- Node.js 20+ (for the frontend outside Docker)
- A base URL, API key, and model ID for any OpenAI-compatible chat-completions endpoint
- A machine with enough RAM for PostgreSQL, Qdrant, Neo4j, and the two BGE model
  services; the first run builds images and downloads model weights into named volumes

### 1. Configure environment

```bash
git clone https://github.com/sainandan2005/enterprise-ai-platform.git
cd enterprise-ai-platform
cp .env.example .env
```

Set these values in `.env`:

| Variable | Why |
|----------|-----|
| `LLM_BASE_URL` | Required for LLM-backed features. Base URL of your OpenAI-compatible endpoint; the client appends `/chat/completions`. There is no default vendor or URL. |
| `LLM_API_KEY` | Required for LLM-backed features. Bearer key for that endpoint. |
| `LLM_MODEL` | Required for LLM-backed features. Model ID sent with each chat-completions request. |
| `SECRET_KEY` | JWT signing secret. Set a long random value; outside `APP_ENV=development` the backend refuses to boot without it. |
| `NEO4J_PASSWORD` | Required by Compose — there is no baked-in default; Compose fails fast if it is unset. |
| `GRAPH_EXTRACTION_ENABLED` | Optional, default `false`. When `true`, upload/reindex extracts document entities and relationships into Neo4j with chunk/evidence provenance (one LLM call per chunk). See [docs/graphrag.md](./docs/graphrag.md). |
| `SEED_DEFAULT_PASSWORD` | Base for the demo account passwords (`<base>-<role>`). Required outside development; in development an unset value generates a random one-time password for newly created accounts and prints it. Set it for stable credentials. |

`LLM_BASE_URL`, `LLM_API_KEY`, and `LLM_MODEL` have no defaults. If any are missing,
LLM-backed features fail with an `LLMError` naming the missing variables; the app can
still boot, but answer generation, LLM classification, query enhancement, and benchmark
runs need a configured endpoint. The optional LLM judge is off by default; when enabled
it uses the same endpoint and key, and its model id comes from `EVAL_JUDGE_MODEL`
(optional; defaults to `LLM_MODEL`).

`.env.example` documents the rest (`DATABASE_URL`, `QDRANT_HOST`, `NEO4J_URI`,
`EMBEDDING_SERVICE_URL`, `RERANKER_SERVICE_URL`, retrieval and chunking knobs,
observability settings). Full reference: [`.env.example`](./.env.example) and
[`docs/deployment/README.md`](./docs/deployment/README.md).

### 2. Start the stack

```bash
docker compose up -d --build       # first run builds images and downloads model weights
docker compose ps                  # wait for healthy services
curl http://localhost:8000/api/v1/health
```

Ten containers start, with every published port bound to `127.0.0.1`: `postgres`
(host port 5433), `qdrant` (6333/6334), `neo4j`
(7474/7687), `embedding-service` (8001), `reranker-service` (8002), `backend` (8000),
`frontend` (3000), `prometheus` (9090), `grafana` (3001), and `otel-collector` (4318).
The backend image runs `python -m app.seed` before starting uvicorn. Compose waits for
PostgreSQL, Qdrant, and Neo4j to be healthy and for the embedding and reranker models
to report healthy before starting the backend, then waits for the backend to pass
`/api/v1/ready` before starting the frontend. The seeder indexes the eight sample
documents into Qdrant when the embedding service and Qdrant are reachable; it is
idempotent and skips documents whose vectors are already present.

Useful URLs: UI <http://localhost:3000>, Swagger <http://localhost:8000/docs>, Qdrant
dashboard <http://localhost:6333/dashboard>, Neo4j Browser <http://localhost:7474>.

### 3. Sign in

Demo accounts are created by the seeder. Passwords are
`<SEED_DEFAULT_PASSWORD>-<role-lowercase>` — for example, the Administrator account
uses `<SEED_DEFAULT_PASSWORD>-administrator`. They are **not** a shared static
password.

| Email | Role | Password |
|-------|------|----------|
| `admin@corp.local` | Administrator | `<SEED_DEFAULT_PASSWORD>-administrator` |
| `hr@corp.local` | HR | `<SEED_DEFAULT_PASSWORD>-hr` |
| `finance@corp.local` | Finance | `<SEED_DEFAULT_PASSWORD>-finance` |
| `eng@corp.local` | Engineering | `<SEED_DEFAULT_PASSWORD>-engineering` |
| `employee@corp.local` | Employee | `<SEED_DEFAULT_PASSWORD>-employee` |

```bash
curl -s -X POST http://localhost:8000/api/v1/auth/login \
  -H "Content-Type: application/json" \
  -d '{"email":"admin@corp.local","password":"<SEED_DEFAULT_PASSWORD>-administrator"}'
```

The seeder never resets an existing account's password: rerunning it leaves existing
demo users untouched, so changing `SEED_DEFAULT_PASSWORD` only affects accounts created
afterwards. If `SEED_DEFAULT_PASSWORD` is unset in development, the seeder generates a
random one-time password for **newly created** accounts and prints it in the backend
log; outside development the variable is required. To rotate a demo password, use the
admin password-reset endpoint or recreate the account/volume.

### 4. Add content and ask questions

What the seeder gives you: demo users, sample business rows (departments, employees,
projects, revenue, leave balances), and the eight sample documents chunked, embedded,
and indexed into Qdrant (when the embedding service and Qdrant are reachable). **It does
not seed Neo4j** — the graph starts empty. A fresh stack is therefore answerable
immediately for the seeded document questions; relationship questions need graph facts
from uploaded/reindexed documents with `GRAPH_EXTRACTION_ENABLED=true` (or run
`scripts/seed_graph_demo.py` for the relationship-rich demo corpus). If indexing was
skipped because infra was still starting, re-run it with
`docker compose exec backend python -m app.seed` from the repository root or
`cd backend && python -m app.seed` — pending or missing vectors are indexed on the
next run.

Uploads update the graph only when `GRAPH_EXTRACTION_ENABLED=true` (one LLM call per
chunk; off by default). Extraction is best-effort: a graph failure leaves the document
indexed and a reindex retries; see [docs/graphrag.md](./docs/graphrag.md) for the
ontology, provenance, relationship-rich demo corpus, and limitations.

To add your own content, upload through the **Documents** page or the API. Upload is allowed
for Administrator, HR, Finance, and Engineering. By default the uploader's role plus
Administrator may retrieve the document; pass explicit `allowed_roles` if other roles
should see it. Administrator is always included in every upload's allowed roles:

```bash
curl -X POST http://localhost:8000/api/v1/documents \
  -H "Authorization: Bearer $TOKEN" \
  -F "file=@handbook.md" \
  -F "title=HR Handbook" \
  -F "department=HR" \
  -F "security_level=Internal" \
  -F "allowed_roles=Administrator,HR,Finance,Engineering,Employee"
```

Then ask a question:

```bash
curl -X POST http://localhost:8000/api/v1/chat \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"message":"What was our Q2 2025 revenue?"}'
```

## Local development

Run infrastructure in Docker and the app code as local processes:

```bash
docker compose up -d postgres qdrant neo4j embedding-service reranker-service

cd backend
python -m pip install -r requirements.txt -r requirements-dev.txt
python -m app.seed
python -m uvicorn app.main:app --reload --port 8000

cd ../frontend
npm ci
npm run dev
```

The backend reads `.env` from `backend/.env` or the repository root. Make sure
`SECRET_KEY` is set (pytest and auth both need it). The PowerShell wrapper
`scripts/dev-up.ps1` automates the same steps: it starts the infrastructure, waits for
model health, runs the seeder (including sample-document indexing), then starts the
backend and frontend, and prints the correct `<SEED_DEFAULT_PASSWORD>-<role>` credential
scheme. See
[`docs/development/README.md`](./docs/development/README.md) for the development guide.

## Environment variables

Full reference: [`.env.example`](./.env.example) and
[`docs/deployment/README.md`](./docs/deployment/README.md).

**Required to run the stack**

- `LLM_BASE_URL` — base URL of any OpenAI-compatible chat-completions endpoint; the
  client appends `/chat/completions`. Required for LLM-backed features; no default
- `LLM_API_KEY` — bearer API key for that endpoint. Required for LLM-backed features;
  no default
- `LLM_MODEL` — model ID sent with each request. Required for LLM-backed features; no
  default
- `SECRET_KEY` — JWT signing secret. Enforced at boot outside development; in
  development, auth fails until it is set
- `NEO4J_PASSWORD` — Neo4j password; Compose fails fast if unset
- `SEED_DEFAULT_PASSWORD` — base for demo account passwords. Required outside
  development; in development, if unset, a random one-time password is generated for
  newly created accounts and printed by the seeder. Always set your own for stable
  credentials.

**Commonly adjusted**

- `EVAL_JUDGE_MODEL` — optional judge model id when `EVAL_JUDGE_ENABLED=true`; defaults
  to `LLM_MODEL` and shares the configured endpoint and key
- `DATABASE_URL`, `QDRANT_HOST`, `QDRANT_PORT`, `NEO4J_URI`, `EMBEDDING_SERVICE_URL`,
  `RERANKER_SERVICE_URL`
- `RETRIEVAL_STRATEGY` (`hybrid` default, or `vector`), `RETRIEVAL_TOP_N` (50),
  `RETRIEVAL_TOP_K` (8), `HYBRID_SEMANTIC_WEIGHT` (0.7), `HYBRID_KEYWORD_WEIGHT` (0.3),
  `SIMILARITY_THRESHOLD` (0.0)
- Query enhancement toggles (all `false` by default): `QUERY_REWRITE_ENABLED`,
  `QUERY_EXPANSION_ENABLED`, `MULTI_QUERY_ENABLED`, `HYDE_ENABLED`; `RERANKER_ENABLED`
  (default `true`); `RERANKER_MODEL_NAME`, `EMBEDDING_MODEL_NAME`
- `MAX_CONTEXT_TOKENS` (4000), `MAX_CHUNKS_IN_CONTEXT` (8), `MAX_UPLOAD_SIZE_MB` (20)
- `OTEL_EXPORTER_OTLP_ENDPOINT`, `PROMETHEUS_ENABLED`, `APP_ENV`

`ENABLE_PARENT_CHILD` appears in `.env.example`, but the application does not read it;
parent expansion is controlled by the chunker's `parent_id` mapping, which currently
adds no extra context (see [limitations](./docs/limitations.md#retrieval-and-ranking)).

## Example questions

Classification is LLM-driven with a keyword fallback, so these are expected routes, not
guarantees. The seeded business data and indexed sample documents make the document and
SQL examples answerable after the seeder runs. Relationship examples need graph facts
from document extraction (`GRAPH_EXTRACTION_ENABLED=true`) or the opt-in demo corpus;
the graph starts empty.

| Category | Example | Planned tools |
|----------|---------|---------------|
| Enterprise RAG | "What is the annual leave policy?" | `enterprise_rag` |
| Enterprise RAG + filesystem | "Summarize the uploaded file about travel expenses." | `filesystem`, `enterprise_rag` |
| Structured data | "What was Q2 2025 revenue?" | `sql` |
| Structured data | "What is the Engineering department budget?" | `sql` |
| Relationship | "Who manages the RAG Platform project?" | `graphrag`, `enterprise_rag` |
| Relationship | "Which technologies does the RAG Platform use?" | `graphrag`, `enterprise_rag` |
| Multi-source | "Compare Q2 2025 revenue with the travel policy." | `sql`, `enterprise_rag` |
| Calculation | "What is 15% of 148,000?" | `calculator` |
| General conversation | "Hello" | none |

GraphRAG questions deliberately plan two tools: graph traversal first, with document
retrieval as a fallback when the graph has no matching entity. This is a documented
trade-off in
[`docs/development/implementation-notes.md`](./docs/development/implementation-notes.md#relationship_query-plans-two-tools-not-one-fr-028).

## Evaluation

The platform measures retrieval, answer quality, abstention safety, and agent
decisions. Every run persists its name, model stack, config fingerprint, dataset hash,
metrics, per-question details, and latency to PostgreSQL (`evaluation_runs`).

- **Dataset:** 57 hand-checked questions over 8 seeded documents — 49 answerable and 8
  unanswerable — across `single_fact`, `multi_hop`, `comparative`, and `unanswerable`
  strata (dataset version 2).
- **Document retrieval (K=8):** `precision_at_8`, `recall_at_8`, `hit_at_1`, `hit_at_3`,
  `mrr`, `ndcg_at_8`.
- **Chunk retrieval (K=8):** `chunk_precision_at_8`, `chunk_recall_at_8`, `chunk_mrr`,
  `chunk_ndcg_at_8`, scored against gold quotes rather than generated chunk IDs.
- **Answer quality:** `answer_correctness` (required-fact coverage),
  `claim_faithfulness`, `groundedness`, `citation_coverage`, `citation_precision`,
  `citation_recall`, `potential_hallucination_rate`.
- **Abstention:** `refusal_correctness` on unanswerable questions,
  `false_refusal_rate` on answerable ones.
- **Agent decisions:** `tool_correctness`, `tool_precision`, `tool_f1`,
  `exact_plan_match` against per-question expected tools.
- **Operations:** retrieval/generation latency, LLM calls, token cost.

The gate compares a run against `backend/tests/evaluation/baseline.json` and fails on
missing metrics, tolerance breaches, empty populations, or a dataset/config hash
mismatch. The committed baseline is a `--repeats 2` recording made on 2026-12-17 on
the configured stack (hybrid retrieval, reranker on, enhancement off, top-k 8), after
the evaluation-integrity and provider-neutral config changes. It records the exact
generation model and endpoint alongside the dataset hash and config fingerprint, so a
run on a different endpoint, model, dataset, or retrieval configuration is refused as
an incompatibility; re-record on your configured stack before using live comparisons
as a quality gate. Formula details and gate policy:
[`docs/evaluation/README.md`](./docs/evaluation/README.md).

**CI vs. live.** The Eval Quality Gate workflow runs deterministic metric/planner unit
tests and replays the recorded baseline with
`python scripts/eval_gate.py --metrics-file tests/evaluation/baseline.json --check-only`.
It never calls an LLM and does not measure live retrieval quality. A live benchmark is
a manual step from `backend/`:

```bash
python scripts/eval_gate.py                  # run the live benchmark, compare to baseline
python scripts/eval_gate.py --repeats 3      # average three live runs
python scripts/eval_gate.py --metrics-file run.json   # replay a recorded payload
```

A live rerun needs the benchmark's 8 `seed-*` documents indexed. The seeder now indexes
them when Qdrant and the embedding service are reachable, so a healthy stack has the
expected corpus; the committed baseline was recorded on that clean 8-document corpus.
The deterministic replay in CI works regardless.

## Testing

```bash
cd backend
python -m pip install -r requirements.txt -r requirements-dev.txt
pytest                  # 398 non-live tests: 338 unit + 60 integration/e2e
pytest -m live          # 5 live-infrastructure tests (Docker stack required)
```

- `tests/unit/` — pure logic with fakes: chunking, retrieval strategies, metrics,
  validators, LLM client, chunking/enhancement, and evaluation gate logic
- `tests/integration/` — API, ingestion, retrieval, reranking, and evaluation flows
  against in-memory/SQLite-backed fakes; no Docker required
- `tests/e2e/` — full chat workflows through the API with faked services
- `tests/integration/test_live_infra.py` — real PostgreSQL (host port 5433), Qdrant
  (6333), Neo4j, embedding (8001), and reranker (8002) checks. Marked `live` and
  deselected by default via `pytest.ini`; they assume `docker compose up -d` and a
  seeded stack.

Pytest reads settings from `.env`, so `SECRET_KEY` must be set. CI sets only
`SECRET_KEY=ci-secret-key` and `DATABASE_URL=sqlite+aiosqlite:///./ci_test.db`; the
test fixtures inject dummy `LLM_*` values and use faked providers, so CI needs no LLM
provider secret.

What CI runs:

- **Backend CI** ([workflow](./.github/workflows/backend-ci.yml)): `pytest -q` (the 398
  non-live tests) on Python 3.11, 3.12, and 3.13.
- **Eval Quality Gate** ([workflow](./.github/workflows/eval-gate.yml)): five
  deterministic test modules plus the recorded-baseline replay. The live benchmark job
  is commented out and triggered manually only.
- **Frontend CI** ([workflow](./.github/workflows/frontend-ci.yml)): `tsc --noEmit`,
  `npm run lint`, and `npm run build`.
- **Docs Lint** ([workflow](./.github/workflows/docs.yml)): checks that `specs/*.md`
  files are present and non-empty.

There is no frontend unit/e2e test suite at this commit; the build, type-check, and
lint are the frontend gates. Artifact-level checks for links in this README/docs are
described in [`docs/development/README.md`](./docs/development/README.md#documentation-checks).

## Observability

Observability is **partial**: the primitives exist and run, but it is not a complete
production telemetry stack.

- **Logs:** structured JSON to stdout with `correlation_id`, `request_id`, `level`,
  `service`, and optional fields (`latency_ms`, `user_id`, `tool`, `document_id`). A
  `LogTap` handler attached to the backend logger mirrors application log records into
  an in-memory ring buffer (max 500) served by `GET /api/v1/admin/logs` alongside
  request access lines. The buffer is volatile and is not a centralized log store.
- **Metrics:** Prometheus counters/histograms/gauges for HTTP requests and latency,
  retrieval latency/candidates, token usage, tool invocations, and rerank calls, exposed
  at `GET /api/v1/metrics`. Prometheus scrapes **only the backend and Qdrant**. The
  embedding and reranker services expose no `/metrics` endpoint, and PostgreSQL/Neo4j
  scrape targets were removed rather than left as permanently down targets; add
  exporters/sidecars before re-adding them.
- **Traces:** manual spans (`retrieval.queries`, `retrieval.rerank`,
  `agent.prompt_build`) are exported over OTLP HTTP to the `otel-collector` container,
  whose pipeline uses the `debug` exporter (the backend's `OTEL_EXPORTER_OTLP_ENDPOINT`
  points at that collector in Compose). There is no trace UI or span storage.
  `setup_tracing(app)` requests FastAPI auto-instrumentation only when the optional
  `opentelemetry-instrumentation-fastapi` package is installed — the pinned
  requirements do not include it, so only manual spans are recorded and the backend
  logs that fact at startup. SQLAlchemy/HTTPX auto-instrumentation is not wired.
- **Grafana:** the Prometheus datasource and the starter dashboard are provisioned from
  `observability/grafana/provisioning/`; the provider path now points at the mounted
  provisioning tree and the datasource uses the stable `prometheus` UID referenced by
  the panels. The invalid log panel was replaced with a metrics-backed panel. There are
  still no alerting rules or SLO dashboards.

Health endpoints: `GET /api/v1/health` (liveness), `GET /api/v1/ready` (PostgreSQL,
Qdrant, Neo4j checks; the Compose backend healthcheck asserts on its `success: true`
body), `GET /api/v1/live` (liveness alias), `GET /api/v1/admin/status` (component
matrix including the AI services),
`GET /api/v1/sql/health`, `GET /api/v1/graph/health`. `GET /api/v1/metrics` is
unauthenticated.

## Security model

This is a demonstration-grade security model, not a hardened one. It shows where
authorization belongs and implements the core controls; the boundaries that are
best-effort or absent are called out in [`docs/limitations.md`](./docs/limitations.md).

| Surface | Mechanism |
|---------|-----------|
| **Authentication** | bcrypt password hashing; HS256 JWT access (default 60 min) and refresh (default 7 days) tokens. Refresh rotates on use: the old refresh `jti` is consumed and reuse is rejected. Logout revokes the access token and, when supplied, the refresh token (the Next.js logout route sends both) |
| **Authorization** | Role checks via `require_roles(...)`; document-scoped metadata filters in Qdrant (`allowed_roles` + per-role `security_rank` ceiling) applied to both semantic and keyword candidate queries before ranking. Document list/get endpoints enforce the same two conditions; an empty `allowed_roles` list matches no role (fail-closed) |
| **Structured data** | Natural-language SQL is LLM-generated then checked by a tokenizer-based guard: single `SELECT` only (CTEs/`WITH` rejected), allowlisted business tables in `public` only, app/auth tables blocked, comments/multiple statements/`INTO`/DML/DDL/locking and dangerous functions rejected, `LIMIT` clamped to 200. Raw SQL through the REST API requires **Administrator** only; natural-language SQL remains available to any authenticated user |
| **Graph** | Natural-language lookup: LLM plans a single-hop intent; backend builds a fixed template with `allowed_roles` + `security_rank` ACL predicates and `LIMIT 25`. Raw Cypher through REST or MCP requires Administrator (regex guard remains for that admin path) |
| **Filesystem** | Reads are confined to `UPLOAD_DIR` using resolved `Path.is_relative_to` containment; the agent path lists filenames only; the MCP server can read file text up to 4,000 characters |
| **MCP** | Identity is **caller-supplied** (`user_email`) and resolved to an active user; unknown/missing users fall back to a least-privilege Employee profile. This is a local trust model, not authentication |
| **Secrets** | Only in `.env` (gitignored); `.env.example` holds placeholders; `SECRET_KEY` is required outside development; `SEED_DEFAULT_PASSWORD` is required outside development (development can generate a random one-time password for new accounts) |

Important caveats, in brief: the SQL guard is a lexical tokenizer + allowlist, not a
full SQL parser or database-enforced read-only role (and there is no statement
timeout); raw Cypher still uses a regex guard and is Administrator-only; natural-language
GraphRAG is ACL-scoped via single-hop templates, while SQL result rows are still unscoped
(any authenticated user can ask a structured question); there is no rate limiting, and password reset does not revoke existing tokens; MCP
callers can assert any existing user's email. See
[limitations](./docs/limitations.md#security-boundaries) for the full treatment.

## MCP support

Four MCP servers expose platform capabilities over **stdio**, built with the MCP
Python SDK (`FastMCP`). They run as local child processes of an MCP client, import the
application container in-process, and talk to the same datastores and tools as the
REST API — they are not separate containers and do not call the backend over HTTP.

| Server | Tools |
|--------|-------|
| `enterprise-rag` | `search_documents(query, top_k=8, user_email="")` |
| `sql` | `ask_business_data(question, user_email="")`, `run_read_only_sql(sql, user_email="")`, `discover_schema()` |
| `graph` | `search_relationships(query, user_email="")`, `run_read_only_cypher(cypher, user_email="")` |
| `filesystem` | `list_files(subdir=".")`, `read_file(path, max_chars=4000)` |

Identity model: the caller passes `user_email`; the server looks the user up in the
platform database and uses that profile for downstream authorization (document filters
on the RAG path; role checks where present). Missing or unknown identities fall back to
an Employee profile. There is **no Bearer-token authentication on MCP**; any local
process that can invoke a server can claim any existing email. Treat these servers as
developer integrations behind a trusted local boundary. Raw SQL and raw Cypher via MCP
require the resolved role to be Administrator (the REST API has the same rule).
Natural-language GraphRAG uses the resolved profile for ACL-scoped templates.

Run a server from `backend/` (imports resolve from the app package):

```bash
cd backend
python -m app.mcp.enterprise_rag_server
```

Configure the MCP client to launch the same module with the same environment
(`DATABASE_URL`, `QDRANT_*`, `NEO4J_*`, `EMBEDDING_SERVICE_URL`, `RERANKER_SERVICE_URL`,
`LLM_BASE_URL`, `LLM_API_KEY`, `LLM_MODEL`, `SECRET_KEY`). The servers are documented in
[`docs/architecture/README.md`](./docs/architecture/README.md#mcp-servers) and the
diagram [`mcp-architecture.mmd`](./docs/architecture/diagrams/mcp-architecture.mmd).

## Limitations and non-goals

The honest short list (full detail with rationale and "what is implemented vs. next"
is in [`docs/limitations.md`](./docs/limitations.md)):

- **No multi-tenancy**; the security model assumes a single synthetic organisation.
- **MCP identity is caller-asserted**; stdio servers assume a trusted local caller.
- **SQL security is a lexical tokenizer + allowlist**, not a full parser or a
  database-enforced read-only role; no `statement_timeout`; raw Cypher is Administrator-only
and regex-guarded; SQL result rows are unscoped, while natural-language GraphRAG is
ACL-scoped via single-hop templates (no aggregates/multi-hop).
- **No conversation memory**; history is stored and viewable, but each question is
  answered independently.
- **Parent–child retrieval is currently ineffective**: the chunker creates one child
  per parent, so "parent expansion" returns the same text.
- **The live evaluation gate is manual and uses a small, self-authored dataset** (57
  questions, 8 documents); CI only replays a recorded baseline.
- **No frontend tests**; no migrations tool; no Kubernetes/Helm path.
- **Local Compose is not production-hardened** (localhost-bound ports and dev
  credentials including a Grafana fallback, no TLS/reverse proxy, single host).
- **Observability is partial** (manual spans only, collector debug exporter, no trace
  UI, no AI-service metrics, no alerting).
- **Admin has no delete-user endpoint**; password reset does not revoke existing
  tokens, and there is no rate limiting or lockout.

## Roadmap

These are directions, not commitments; items listed under limitations are not fixed
merely by appearing here.

- [ ] Make parent–child expansion meaningful (parents larger than children)
- [ ] Enforce read-only database roles for SQL and Cypher at the datastore layer
- [ ] Add a SQL `statement_timeout` and replace the lexical SQL guard with a parser or
      database-enforced read-only role
- [ ] Password-reset token revocation, rate limiting, and account lockout
- [ ] Conversation memory and multi-turn context (with explicit scope controls)
- [ ] Semantic and code-aware chunking strategies
- [ ] Web search and multi-agent coordination
- [ ] LLM-as-judge answer grading with human review (the optional judge is wired but
      disabled by default and does not replace deterministic scores)
- [ ] Kubernetes/Helm deployment path and database migrations
- [ ] Tenant-aware access control
- [ ] Trace backend (e.g. Tempo) and alerting; Prometheus scrape, Grafana datasource,
      and starter dashboard are wired
- [ ] Frontend test suite

## Contributing

Contributions are welcome. Read [`.github/CONTRIBUTING.md`](./.github/CONTRIBUTING.md)
and [`docs/development/README.md`](./docs/development/README.md) first. The specs in
[`specs/`](./specs/) describe intended behaviour; where code and spec differ, document
the deviation in
[`docs/development/implementation-notes.md`](./docs/development/implementation-notes.md).
Add or update tests and run `cd backend && pytest` before opening a PR. Do not include
`.env` files or real credentials.

## License

MIT — see [`LICENSE`](./LICENSE).

## Acknowledgements

Built with FastAPI, LangGraph, Qdrant, Neo4j, PostgreSQL, any OpenAI-compatible
chat-completions endpoint, BGE models via sentence-transformers, Next.js, Prometheus, Grafana,
OpenTelemetry, and the MCP Python SDK — all open-source foundations that make this
kind of platform possible.

---

<div align="center">
Reference architecture · <a href="./docs/README.md">full documentation</a> · <a href="./specs/">specifications</a> · <a href="./.github/CONTRIBUTING.md">contribute</a> · <a href="./docs/limitations.md">limitations &amp; non-goals</a>
</div>
