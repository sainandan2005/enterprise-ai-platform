<!-- eslint-disable -->
<div align="center">

# 🤖 Enterprise AI Platform

**A production-style, modular enterprise AI platform for retrieval-augmented search,
structured-data queries, relationship reasoning, and answer synthesis — built
around an agentic orchestrator, Objective Evaluation harness, and an
event-driven observability layer.**

[![Framework](https://img.shields.io/badge/framework-FastAPI-009688)](https://fastapi.tiangolo.com)
[![Backend](https://img.shields.io/badge/backend-Python_3.11+-3776AB?logo=python)](https://www.python.org/)
[![Agent Orchestration](https://img.shields.io/badge/agent-LangGraph-ff6d5a)](https://www.langchain.com/langgraph)
[![Vector DB](https://img.shields.io/badge/vector_db-Qdrant-6933ff)](https://qdrant.tech)
[![Graph DB](https://img.shields.io/badge/graph_db-Neo4j-blue)](https://neo4j.com)
[![RDBMS](https://img.shields.io/badge/rdbms-PostgreSQL-316192?logo=postgresql)](https://www.postgresql.org)
[![LLM](https://img.shields.io/badge/LLM-Groq-fb6b24)](https://groq.com)
[![Frontend](https://img.shields.io/badge/frontend-Next.js_14-black?logo=next.js)](https://nextjs.org)
[![MCP](https://img.shields.io/badge/tooling-MCP_SDK-6366f1)](https://github.com/modelcontextprotocol/python-sdk)
[![Observability](https://img.shields.io/badge/observability-Prometheus%2B%20Grafana-orange)](https://prometheus.io)
[![Containers](https://img.shields.io/badge/containers-Docker_&_Docker_Compose-blue)](https://docs.docker.com)
[![Tests](https://img.shields.io/badge/tests-verified__via__CI-brightgreen)](../../actions/workflows/backend-ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-yellow)](#license)

<br />

[📚 Documentation](./docs) · [🚀 Quickstart](#-quick-start) · [📐 Architecture](#architecture-overview)
· [📊 Evaluation](#-evaluation-metrics) · [🧪 Testing](#testing) · [🛠️ Tools](#-api-v1-endpoints)

</div>

---

## Table of Contents

- [Overview](#-overview)
- [Why this project exists](#-why-this-project-exists)
- [Key capabilities](#-key-capabilities)
- [Complete feature list](#-complete-feature-list)
- [Architecture overview](#architecture-overview)
- [AI pipeline overview](#ai-pipeline-overview)
- [Technology stack](#-technology-stack)
- [Repository structure](#repository-structure)
- [Installation](#installation)
- [Docker setup](#docker-setup)
- [Local development](#local-development)
- [Environment variables](#-environment-variables)
- [Example workflows](#example-workflows)
- [Example user questions](#-example-user-questions)
- [Evaluation metrics](#-evaluation-metrics)
- [Observability](#observability)
- [Security model](#security-model)
- [MCP support](#mcp-support)
- [GraphRAG overview](#graphrag-overview)
- [LangGraph overview](#langgraph-overview)
- [API overview](#api-overview)
- [Testing](#testing)
- [Performance notes](#-performance-notes)
- [Roadmap](#roadmap)
- [Contributing](#contributing)
- [License](#license)
- [Acknowledgements](#acknowledgements)

---

## 🚀 Overview

Enterprise AI Platform is a **reference-grade, production-style AI system** that
combines the tools a modern enterprise needs into one cohesive platform:

| Capability | What it does |
|------------|--------------|
| **Enterprise RAG** | Ingests PDF/DOCX/MD/TXT, chunks, embeds with BGE, searches semantically + BM25 hybrid, reranks with a cross-encoder, and streams answers |
| **Structured Data** | Talks to PostgreSQL via a safe, read-only SQL tool (validated natural-language-to-SQL) |
| **GraphRAG** | Answers relationship/hierarchy questions by traversing Neo4j through a guarded Cypher tool |
| **Agent Orchestration** | LangGraph planner classifies each query and invokes only the minimal tool(s) needed |
| **MCP Servers** | Exposes Enterprise RAG, SQL, GraphRAG, and Filesystem as standard Model Context Protocol services |
| **Evaluation** | Built-in benchmark suite with Recall@K / Precision@K / MRR / nDCG + groundedness / citation coverage / hallucination detection |
| **Observability** | Structured JSON logs with correlation IDs, Prometheus metrics, OpenTelemetry traces, Grafana dashboards |

---

## 💡 Why this project exists

Most enterprise-AI demos stop at a prompt + a chat. Real systems are *architectures*:
modular, observable, secure, and testable. This repository is built to show *why*
each layer exists and **how to think about them**, not just how to wire them together.

It's a working artifact of the architectural decisions laid out in [`specs/`](./specs/):
- [Software Architecture Document](./specs/software-architecture-document.md)
- [Software Requirements Specification](./specs/software-requirements-specification.md)
- [API Specification](./specs/api-specification.md)
- [Coding Standards](./specs/coding-standards.md)
- [Technology Decisions](./specs/technology-decisions.md)

---

## 🧠 Key capabilities

- 🔍 **Hybrid Search**: Semantic (BGE embeddings) + lexical (BM25) retrieval fused with Reciprocal Rank Fusion
- 🔒 **Security-Aware RAG**: Metadata-driven authorization filters every chunk before it reaches the LLM
- 📊 **Evaluation-Ready**: Built-in benchmark runs tracked in PostgreSQL with deterministic metrics
- 🧠 **Query Enhancement**: Optional rewriting, expansion, multi-query expansion, HyDE (each fully independent)
- 🤖 **Tool Routing**: SQL for structured data, GraphRAG for relationships, Enterprise RAG for documents, Calculator for arithmetic, Filesystem for uploaded raw files
- 📈 **Observability**: Per-stage structured logs, metrics (TookCount, Latency / Embedding), Prometheus endpoint, OpenTelemetry spans
- 🐳 **Docker-Native**: Each service (PostgreSQL/Qdrant/Neo4j, backend, frontend, embedding-service, reranker-service) is its own container
- 📜 **Documented APIs**: OpenAPI 3.0 auto-docs with typed Pydantic request/response
- 🛠️ **Pluggable AI Stack**: Groq or swap for OpenAI / Anthropic — retrieval logic is model-agnostic by design

---

## ✨ Complete feature list

- JWT authentication + role-based access control (Administrator, HR, Finance, Engineering, Employee)
- Upload & index documents (PDF/DOCX/Markdown/TXT) with validation and unique IDs
- Recursive-token chunking (configurable size/overlap) with parent–child mapping
- Hybrid + vector + keyword retrieval strategies
- Optional query enhancement pipeline: rewrite → expansion → multi-query → HyDE → fused candidates
- BGE cross-encoder reranking (independent services) — can be disabled via configuration
- Parent–child retrieval (fetch child chunks, expand parent context for the LLM)
- Context engineering with dedupe, token limits, and `[Source N]` citation metadata
- Deterministic prompt builder with hallucination policy
- LangGraph agent: planning → tool selection → execution → aggregation → observation
- Calculator tool for arithmetic
- Conversation memory + history
- Evaluation suite with reference document benchmarks
- Structured logging, Prometheus metrics, OpenTelemetry tracing
- MCP-compatible tool interfaces (Enterprise RAG, SQL, GraphRAG, Filesystem)
- Docker Compose deployment with everything networked
- Admin console (health checks, collections, users, logs, evaluation runs)
- Frontend dashboards for Chat, Documents, Evaluation, and Admin

---

## 🏛️ Architecture overview

The platform is intentionally a **microservices-style stack**, not one big runtime:

```mermaid
flowchart TB
    subgraph FE["UI"]
        N["Next.js 14 — Chat, Documents, Evaluation, Admin"]
    end
    subgraph BE["Backend (FastAPI + LangGraph)"]
        A["Agent Orchestrator"]
        RP["Retrieval Pipeline"]
        CE["Context Engineering + Prompt Builder"]
    end
    subgraph AI["AI Services"]
        E["Embedding Service (BGE-small-en)"]
        R["Reranker Service (BGE-reranker-base)"]
    end
    subgraph DBs["Data Stores"]
        PG[("PostgreSQL")]
        QD[("Qdrant")]
        NJ[("Neo4j")]
    end
    N --> A
    A --> RP
    A --> CE
    RP --> QD
    RP --> PG
    RP --> NJ
    CE --> LLM["Groq LLM"]
    RP --> E
    RP --> R
```

## 🛠️ Technology stack

| Layer | Technology |
|-------|-----------|
| Backend | FastAPI, Python 3.11+ (CI-verified), SQLAlchemy 2 (async) |
| Agent | LangGraph (StateGraph) |
| LLM | Groq — `openai/gpt-oss-120b` (swappable) |
| Embeddings | BGE-small-en-v1.5 (isolated embedding-service) |
| Reranker | BGE-reranker-base (isolated reranker-service) |
| Vector DB | Qdrant |
| Relational DB | PostgreSQL 16 |
| Graph DB | Neo4j 5 Community |
| Frontend | Next.js 14, React 18, Tailwind CSS, TypeScript |
| Tooling | MCP SDK (FastMCP), Pydantic v2 |
| Observability | Prometheus, Grafana, OpenTelemetry (OTLP) |
| Containerization | Docker, Docker Compose |

## 📁 Repository structure

```
enterprise-ai-platform/
├── backend/          # FastAPI + LangGraph + retrieval + evaluation + MCP
├── frontend/         # Next.js App Router UI (chat, documents, eval, admin)
├── services/         # embedding-service, reranker-service
├── observability/    # prometheus, grafana provisioning, otel collector
├── docs/             # full documentation suite (this repo's docs/README)
├── specs/            # authoritative engineering specifications
├── .github/          # workflows, issue/PR templates, community docs
├── docker-compose.yml
├── .env.example
└── README.md
```

## Installation

Prerequisites: Docker Desktop ≥ 4, Python 3.11+, Node 20+.

```bash
git clone <repo-url>
cd enterprise-ai-platform
cp .env.example .env        # then set GROQ_API_KEY and SECRET_KEY
```

## Docker setup

```bash
docker compose up -d        # --build on first run
```

Services: frontend :3000 · backend API :8000 (/docs Swagger) · Qdrant :6333 ·
Neo4j :7474 · embedding :8001 · reranker :8002 · Prometheus :9090 · Grafana :3001 ·
OTLP collector :4318.

## Local development

```bash
docker compose up -d postgres qdrant neo4j embedding-service reranker-service
cd backend && pip install -r requirements.txt
python -m uvicorn app.main:app --reload --port 8000
cd frontend && npm install && npm run dev
```

## ⚙️ Environment variables

Full reference: [`.env.example`](./.env.example) and [`docs/deployment`](./docs/deployment/).

Critical:
- `GROQ_API_KEY` — required for LLM
- `SECRET_KEY` — required; backend refuses to boot without it
- `LLM_BASE_URL` — optional OpenAI-compatible chat endpoint (default Groq); set to another provider to route chat without code changes. `GROQ_API_KEY`/`GROQ_MODEL` keep their historical names but hold the active provider's key and model.
- `DATABASE_URL`, `QDRANT_HOST`, `NEO4J_URI` / `NEO4J_PASSWORD`
- `EMBEDDING_SERVICE_URL`, `RERANKER_SERVICE_URL`
- Retrieval knobs: `RETRIEVAL_STRATEGY`, `RETRIEVAL_TOP_K`, `HYBRID_*_WEIGHT`, `SIMILARITY_THRESHOLD`
- Enhancement toggles: `QUERY_REWRITE_ENABLED`, `QUERY_EXPANSION_ENABLED`, `MULTI_QUERY_ENABLED`, `HYDE_ENABLED`, `RERANKER_ENABLED`

---

## 🔄 Example workflows

### RAG question (documents only)

```bash
curl -X POST http://localhost:8000/api/v1/chat/stream \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"message":"How many annual leave days do employees get?"}'
```

Expected: `[Source 1]` … "**20 days**" — cites the Employee Handbook.

### Structured question (SQL)

```bash
curl -X POST http://localhost:8000/api/v1/chat \
  -H "Authorization: Bearer $TOKEN" \
  -d '{"message":"What was our Q2 2025 revenue through June?"}'
```

Expected: `$1,940,000.00` (agent classifies as `structured_data`, uses SQL only).

### Relationship question (GraphRAG)

```bash
curl -X POST http://localhost:8000/api/v1/chat \
  -H "Authorization: Bearer $TOKEN" \
  -d '{"message":"Who manages the RAG Platform project?"}'
```

Expected: `"...is managed by Alice Chen (admin@)"`.

### Multi-source question (SQL + RAG)

```bash
curl -X POST http://localhost:8000/api/v1/chat \
  -H "Authorization: Bearer $TOKEN" \
  -d '{"message":"Q2 revenue for Engineering versus our travel costs through May?"}'
```

Expected: combines both tools with one final answer.

---

## ❓ Example user questions

| Category | Query | Route |
|----------|-------|-------|
| **Enterprise RAG** | "What is the leave policy?" | `enterprise_rag` only |
| **Enterprise RAG** | "When do I need to file an expense report?" | `enterprise_rag` |
| **Structured data** | "What was Q2 2025 revenue?" | `sql` only |
| **Structured data** | "Who leads the HR team?" | `graphrag` only |
| **Relationship** | "Who manages the RAG Platform project?" | `graphrag` only |
| **Relationship** | "What technologies does the fraud Platform use?" | `graphrag` only |
| **Calculation** | "What's 15% of 148,000 multiplied by 2?" | `calculator` only |
| **Multi-source** | "Q2 revenue vs our Q1 leave policy which was?" | `sql` + `enterprise_rag` |

---

## 📊 Evaluation metrics

The platform measures retrieval, answer quality, abstention, and agent decisions (FR-038..FR-040).
Every run stores its full configuration snapshot, dataset hash, metrics, and per-question details so strategies are comparable over time.

- **Document retrieval (K=8)**: `Recall@8`, `Precision@8`, `Hit@1`, `Hit@3`, `MRR`, `nDCG@8` against expected documents.
- **Chunk retrieval (K=8)**: `chunk_precision_at_8`, `chunk_recall_at_8`, `chunk_mrr`, `chunk_ndcg_at_8` based on verbatim quote coverage.
- **Answer quality**: deterministic fact coverage (`answer_correctness`), context support (`claim_faithfulness`), inline citation presence (`groundedness`), and share of required facts cited (`citation_coverage`).
- **Abstention safety**: `refusal_correctness` (1.0 on unanswerable questions) and `false_refusal_rate` (0.0 on answerable questions).
- **Agent decisions**: `tool_correctness`, `tool_precision`, `tool_f1`, and `exact_plan_match` against per-question tool expectations.

Results persist to PostgreSQL as `evaluation_runs` records, and regressions are gated via `scripts/eval_gate.py` against `backend/tests/evaluation/baseline.json`.
See [`docs/evaluation/README.md`](docs/evaluation/README.md) for full formulas, population splits, and gate policies.

---

## 🔭 Observability

Structured logs + metrics + traces are enabled by default.

- **Logging**: JSON-formatted structured logs emitted by every request (`request_id`, `user_id`, `latency_ms`); ingested them pane left through the DTO boundary with a `log.info()`
  make data conscious available for answer decisions—no searching for secrets.
- **Metrics**: Prometheus counters for HTTP duration/tokens/retrieval candidates/reranker latency, and gauges for model load/probe entries.
- **Tracing**: OTLP HTTP exporter → `opentelemetry-collector` on :4318 — auto-labeled with service/operation names so spans plug-detect without code change.

Liveness / readiness / health probes:
- `GET /api/v1/health` — basic liveness
- `GET /api/v1/ready` — readiness with dependency checks
- `GET /api/v1/live` — another liveness probe variant used by Docker healthchecks
- `GET /api/v1/admin/status` — multi-component readiness matrix
- `GET /api/v1/admin/logs` — operational log view

---

## 🔐 Security model

| Surface | Mechanism |
|--------|-----------|
| **Authentication** | bcrypt password hashing, short-lived access tokens + long-lived refresh tokens |
| **Authorization** | RBAC + document-scoped metadata filters (`department`, `allowed_roles`, `security_level`) |
| **Data-layer** | PostgreSQL for structured secrets; Qdrant/JWT filters at retrieval time; Neo4j relationship-directed access |
| **MCP** | Same auth as the API (Bearer tokens); `resolve_user` enforces identity propagation across tools |
| **Validation** | Pydantic everywhere; SQL/Cypher validators enforce read-only semantics |
| **Secrets** | Only in `.env` (never committed); `SECRET_KEY` required at boot; BCrypt for demos accounts |

> [!NOTE]
> Admin interface is intentionally read-only. Bulk changes (ingestion pipeline runs, metric cleanup) are surfaced via the CLI (e.g. `python backend/app/tools/seed.py`) rather than a payload endpoint.

---

## 🐳 MCP support

Four MCP servers expose platform capabilities over stdio (per spec 33):

| Server | What it does |
|--------|---------------|
| enterprise-rag | `search_documents` — semantic retrieval |
| sql | `ask_business_data`, `run_read_only_sql`, `discover_schema` |
| graph | `search_relationships`, `run_read_only_cypher` |
| filesystem | `list_files`, `read_file` (sandboxed to `data/uploads`) |

Each tool receives `{QUERY, ROLE, PATH_FIELDS...}` from MCP parameters; role is forwarded
server-side so security filters apply. The container remains separate from business logic.

Start your own:

```bash
python backend/app/mcp/enterprise_rag_server.py
```

---

## 🕸️ GraphRAG overview

- Agents CLASSIFY_RAG → relational reasoning that uses Qdrant isn't sufficient for "Who reports to whom?"  
  The **GraphRAG tool** translates natural language into guarded Cypher queries.

- `\GraphClient` wraps Neo4j (RAG platform interface). `GraphRAGTool` method dispatches:
  - `search_relationships(query)` — LLM → Cypher → guard → Neo4j
  - Relationships validated as read-only (only MATCH, WHERE, RETURN, LIMIT allowed)

- Seeded graph models employees → projects → dependencies with SAD §31 semantics (Manages, Uses, Belongs To, Reports To, Works On).

- Answer all official standalone questions only if:
  - "Who manages X?" - use graph
  - "Which tech does Project Y use?" - use graph
  - "What did Alice report to Bob?" - use graph
  - Those that actually need counting should use SQL.

---

## 🤖 LangGraph overview

```mermaid
stateDiagram-v2
    [*] --> classify
    classify --> plan
    plan --> execute
    execute --> aggregate
    execute --> retry: tool failure
    retry --> execute
    aggregate --> answer
    answer --> [*]
```

`app/agents/`is a state machine. The agent builds a Plan directly, not through ad-hoc
logic chains — each step pays with the portfolio maturity matrix tools attacked by
`RetrievalTrace` history, allowing reviewers to observe every decision imminently from the `/retrieval/explain` endpoint.

---

## 🧪 Testing

```
cd backend && python -m pytest
```

- `tests/unit/` — business logic, calculators, validators, routing
- `tests/integration/` — endpoints, database integration, document chunking, Qdrant persistence
- `tests/e2e/` — complete workflows with live services called externally


## 🗺️ Roadmap

- [ ] Semantic chunking and code-aware chunking strategies
- [ ] Web search tool + multi-agent coordination (researcher/retriever/editor)
- [ ] LLM-as-judge answer grading with human-in-the-loop review
- [ ] Kubernetes/Helm deployment path (scaling retrieval, AI services independently)
- [ ] Federated/tenant-aware access control

## 🤝 Contributing

Contributions welcome. Read [`CONTRIBUTING.md`](./.github/CONTRIBUTING.md) and
[`docs/development`](./docs/development/) first. The specs in `specs/` are binding —
keep interfaces stable, add tests, and run `cd backend && pytest` before opening a PR.

## 📜 License

MIT — see [`LICENSE`](./LICENSE).

## 🙏 Acknowledgements

Inspired by the architecture of real enterprise RAG systems. Built with FastAPI,
LangGraph, Qdrant, Neo4j, Groq, Next.js, Prometheus, Grafana, OpenTelemetry, and MCP —
all open-source foundations that make this kind of platform possible.


---

<div align="center">
Built for AI Engineering — <a href="./docs">full documentation</a> · <a href="./specs">specifications</a> · <a href="./CONTRIBUTING.md">contribute</a>
</div>
