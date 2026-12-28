# Documentation

Welcome. This is the entry point to the documentation suite. The `specs/` directory
holds the engineering specifications — requirements, architecture, API contract,
technology decisions, and coding standards. This `docs/` tree explains **how the
implementation currently works**, where it deliberately departs from the specs, and
what it does not yet do.

> **Status:** Enterprise AI Platform is a **reference architecture and portfolio
> project**, not a production-hardened product. Start with
> [Limitations and non-goals](./limitations.md) to see the boundaries before reading
> the rest.

## Map of the documentation

| Section | Purpose |
|---------|---------|
| [Limitations and non-goals](./limitations.md) | Honest boundaries, current gaps, and the implemented-vs-next table |
| [Architecture](./architecture/README.md) | Runtime topology, request flow, MCP model, and all 32 Mermaid diagrams |
| [Deployment](./deployment/README.md) | Docker Compose, environment variables, startup, persistence |
| [Development](./development/README.md) | Repository layout, local setup, testing, contribution workflow |
| [Implementation notes](./development/implementation-notes.md) | Deliberate deviations and design rationale |
| [API](./api/README.md) | Human-readable reference for `/api/v1` |
| [Security](./security/README.md) | Auth, authorization, metadata filtering, tool safety, MCP trust model |
| [Evaluation](./evaluation/README.md) | Dataset, metrics, formulas, gate policy, CI vs. live runs; [expanded suite](./evaluation/expanded_benchmark.md) |
| [Troubleshooting](./troubleshooting/README.md) | Common operational issues and fixes |
| [FAQ](./faq/README.md) | Short answers to common platform questions |

Specifications remain the source of truth for *requirements*. Where the code and a
spec disagree, [`implementation-notes.md`](./development/implementation-notes.md)
records the intended deviation, and this suite describes what the code actually does.
Known gaps are tracked in [`limitations.md`](./limitations.md).

## Overview

**Enterprise AI Platform** is a reference implementation that answers questions from
enterprise knowledge — documents, relational business data, and a relationship graph —
and shows its work through citations and an evaluation harness. It is composed of:

- **Backend** (`backend/`): FastAPI + Pydantic v2 + LangGraph + OpenTelemetry SDK
- **Frontend** (`frontend/`): Next.js 14 App Router + React 18 + TypeScript + Tailwind
  CSS (no external component kit)
- **Stores**: PostgreSQL 16 (users, documents, business data, conversations,
  evaluation runs), Qdrant (chunks + vectors), Neo4j 5 Community (org graph)
- **AI services**: `embedding-service` (BAAI/bge-small-en-v1.5, FastAPI on :8001) and
  `reranker-service` (BAAI/bge-reranker-base, FastAPI on :8002); chat completions go
  to any OpenAI-compatible endpoint you configure with `LLM_BASE_URL`, `LLM_API_KEY`,
  and `LLM_MODEL` (all required for LLM-backed features; no vendor or model default)
- **MCP servers**: four **stdio** servers built with the MCP Python SDK (`FastMCP`):
  Enterprise RAG, SQL, Graph, Filesystem. They are local processes, not containers,
  and they do not call the backend over HTTP
- **Observability**: structured JSON logs (mirrored into the admin ring buffer by a
  LogTap), Prometheus scraping the backend + Qdrant, a provisioned Grafana datasource
  and dashboard, and manual OTLP spans to a local collector (debug exporter). This
  wiring is partial; there is no trace UI or span storage, and the AI services emit no
  Prometheus metrics
- **Evaluation**: a 57-question benchmark (49 answerable, 8 unanswerable) over 8 seeded
  documents, with a deterministic baseline-replay gate in CI and a manual live gate. The
  committed baseline was re-recorded on 2026-12-17 with `--repeats 2` on the configured
  stack after the metric/context-alignment and provider-neutral config changes; see
  [Evaluation](./evaluation/README.md)

## What's in the box

`docker compose up -d` starts **10 containers** on one shared network. Published ports
are bound to `127.0.0.1`; images are pinned, PostgreSQL uses `scram-sha-256` password
auth, and startup is health-gated (the backend waits for the model services and the
frontend waits for the backend's `/api/v1/ready`):

| Container | Image / build | Role | Host port(s) |
|-----------|---------------|------|--------------|
| `postgres` | `postgres:16-alpine` | System of record: users, documents, business data, conversations, evaluation runs | 5433 → 5432 |
| `qdrant` | `qdrant/qdrant` | Chunk text, metadata payloads, and vectors (`enterprise-documents`) | 6333, 6334 |
| `neo4j` | `neo4j:5-community` | Document-derived provenance graph (employees, departments, projects, technologies); starts empty, no demo seed | 7474, 7687 |
| `embedding-service` | `services/embedding-service` | BGE-small-en-v1.5 embeddings behind FastAPI (`/embed`, `/health`) | 8001 |
| `reranker-service` | `services/reranker-service` | BGE-reranker-base cross-encoder behind FastAPI (`/rerank`, `/health`) | 8002 |
| `backend` | `backend/` | FastAPI API + LangGraph agent + retrieval + evaluation; runs the seeder first | 8000 |
| `frontend` | `frontend/` | Next.js UI: Chat, Documents, Evaluation, Admin | 3000 |
| `prometheus` | `prom/prometheus` | Scrapes the backend's `/api/v1/metrics` and Qdrant only (no exporters for Postgres/Neo4j or AI services) | 9090 |
| `grafana` | `grafana/grafana` | Prometheus datasource and starter dashboard provisioned from the mounted provisioning tree | 3001 → 3000 |
| `otel-collector` | `otel/opentelemetry-collector-contrib` | Receives OTLP HTTP spans, `debug` exporter | 4318 |

The `backend` container's command is `python -m app.seed && uvicorn ...`. The seeder
creates missing demo users and business rows, and indexes the eight sample documents
  into Qdrant when infra is reachable (idempotent; re-run to fill missing vectors). It
  does not seed Neo4j.
Qdrant when the embedding service and Qdrant are reachable (idempotent; re-run to fill
missing vectors). Because Compose waits for both model services to be healthy, the
normal `docker compose up -d` path yields a searchable demo corpus. Existing demo
passwords are never reset by seeding. Details:
[Quickstart](../README.md#quickstart) and
[Limitations § Seeding and demo data](./limitations.md#seeding-and-demo-data).

For the container-by-container topology, the request walkthrough, and the complete
diagram index, continue to [Architecture](./architecture/README.md).
