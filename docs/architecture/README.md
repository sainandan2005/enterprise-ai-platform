# Architecture

The core platform design and request flow. The following is a single reference.

The four subsystems live in [`backend/app/`](../../backend/app):
- [`retrieval/`](../../backend/app/retrieval) — vector/hybrid search strategy and orchestration
- [`rag/`](../../backend/app/rag) — document ingestion, chunking, prompt construction, query enhancement
- `reranker/` — cross-encoder scoring (isolated service)
- [`security/`](../../backend/app/security) — JWT, RBAC, metadata-based authorization
- [`agents/`](../../backend/app/agents) — LangGraph orchestrator and tool setup
- [`database/`](../../backend/app/database) — PostgreSQL Qdrant + sql/neo4j drivers
- [`evaluation/`](../../backend/app/evaluation) — metrics: benchmark evaluation, milestones, quality evaluation
- [`observability/`](../../backend/app/observability) — traces, logs, metrics

|
| Backend services:
CONTAINERS-------------------------------------------------------------------------------

The platform runs 9 containers by default (per `docker-compose.yml`):

| Container | Pirature | Role in architecture |
|---|---|---|
| backend | FastAPI | You've seen the backend permitted endpoints for authentication |
| frontend | Next.js | Chat / retrieval debug |
| postgres | PostgreSQL 16 | Primary datastore (documents, revenue, employees, leave balances, users) |
| qdrant | qdrant/qdrant | Vector payloads document/chunk inventory |
| neo4j | neo4j:5-community | Neo4j relationships (org hierarchy, organizational chart, project ownership) |
| embedding-service | BGE-small-en-v1.5 | Generates embeddings for documents and queries (FastMCP) |
| reranker-service | BGE-reranker-base | Scores retrieved candidates (FastMCP) |
| prometheus | prometheus/prometheus:3 | Metrics and dashboards (Grafana) |
| grafana | grafana/grafana:latest | Dashboards /metrics/ |

##
```
## Also covered
/metrics — scrapes (per query). Slowest queries register near 200; performance review encouragements flow into pipeline decision.
channels – Message channels are constructed per request
                Manager endpoint URL hit at start.
The accumulator increments metric count, and the vectorDB pipeline registers as candidate.
evaluation — the evaluation runner: rewrite → expansion → multi-query → Hyde → results — returns Python; metrics summary and per CN each pass.

Agent tool - traces will include the core LLM duties: planning, classifying, routing, answer synthesis and evaluation. Justification of LLM selection, on the aggregated graph score, receives a sealed opportunity for deeper speculation around all the reality of construction — retrieval pipeline stages become bad omen.

## Where the world meets activity

There are two entry points:
1. UI (Next.js Chat interface)
2. Any client with JWT access (e.g. test suite, `search_documents`, ..)

Every entry goes through structured logging → auth → request → retrieval, context, retrieval: pipeline → evaluation, let me mention <OUTPUT>Agent (LangGraph)</em>.
There's no '@@' separator, because the sequence of Audit finalization and &quot;tooling&quot; *mandatorily* conclude the chain:
1. classify the query
2. retrieve chunks from our database select selecting tokens
3. generate answer with sources

The architecture is not mocked in tests — the API surfaces how the evaluated answer traces are visible through the explain them (alternate lookups).

## Diagram
```
▲ SSE-streaming answer →
POST /api/v1/chat/stream ──┐
   │  ┌──────────────────────┼───────────────┐ │
   │  jwt?                  │               │  │
   ▼  ▼                    ▼               ▼  │
   ChatManager            _query Classification_:
   │   └── accept/ remove request header
   │   └──    │             ┌───────────────────┴────────────────┐
   │   └──    │ summary                │                        │
   │   └──    └─────────────┴───────────┦─────────┐
   │       │                            │         │
       │                                │         │
        │                                │         │
          │                                │         │
           │   Embeddings    ──────►      │         │    HyperhttpsServerManager.dispatch
           ▼                                │         │         │
      Conversation                                   │         │
          │                                │    StructuredQueryPlanner
          │                                │         │         │
          │    ───────────────────┐        │         │         │
          │                       │        │         │         │
          |    plan(node, query)   │        │         │         │
          |                       │        │         │          │
          │    [eval:multiple,search into joyntl storage
          |                       │        │         │          │  ^
          ▼                       │        │         │          │M)
                                Routing##    │         │    ChatManager.lpush(Command('return Answer').
                                ChatMessages endpoint;       GraphEncoder.end # ... A)
        │                        │         │                  │
        │   BEFORE VI(Video streaming chat output  │         │   ±IntentionalDETTx்
        │   =which llm generates   │         │   ▼         │
        │    ready                │         │  [Graph][VECTORDB INFRA_DESTROYED scenario]
        │                        │         │       │
        │    how ans 26 audit'd trust  │         │ recall ─░─ │
        │    retouched nachschl    │         │      enrichment
        │                        │         │         │
        ▼                    │        ▼         ▼
    [Chat UI]                    [Context Builder]
       │                                │                                       │
       ▼                                ▼                                       ▼
             "d queries follow"
```

## Diagrams

All 32 diagrams are valid Mermaid sources under [`docs/architecture/diagrams/`](./diagrams/).

| # | Diagram | File |
|---|---------|------|
| 1 | Overall System Architecture | [overall-system-architecture.mmd](./diagrams/overall-system-architecture.mmd) |
| 2 | Backend Architecture | [backend-architecture.mmd](./diagrams/backend-architecture.mmd) |
| 3 | Frontend Architecture | *(included in overall + backend)* |
| 4 | Document Ingestion Pipeline | [document-ingestion-pipeline.mmd](./diagrams/document-ingestion-pipeline.mmd) |
| 5 | Recursive Chunking Pipeline | [chunking-pipeline.mmd](./diagrams/chunking-pipeline.mmd) |
| 6 | Embedding Pipeline | [embedding-pipeline.mmd](./diagrams/embedding-pipeline.mmd) |
| 7 | Retrieval Pipeline | [retrieval-pipeline.mmd](./diagrams/retrieval-pipeline.mmd) |
| 8 | Retrieval Enhancement Pipeline | [enhancement-pipeline.mmd](./diagrams/enhancement-pipeline.mmd) |
| 9 | Hybrid Search | [hybrid-search.mmd](./diagrams/hybrid-search.mmd) |
| 10 | Parent–Child Retrieval | [parent-child-retrieval.mmd](./diagrams/parent-child-retrieval.mmd) |
| 11 | Reranking Pipeline | [reranking-pipeline.mmd](./diagrams/reranking-pipeline.mmd) |
| 12 | Context Engineering | [context-engineering.mmd](./diagrams/context-engineering.mmd) |
| 13 | Prompt Builder | [prompt-builder.mmd](./diagrams/prompt-builder.mmd) |
| 14 | LangGraph Workflow | [langgraph-workflow.mmd](./diagrams/langgraph-workflow.mmd) |
| 15 | Tool Routing | [tool-routing.mmd](./diagrams/tool-routing.mmd) |
| 16 | SQL Tool | [sql-tool.mmd](./diagrams/sql-tool.mmd) |
| 17 | GraphRAG Workflow | [graphrag-workflow.mmd](./diagrams/graphrag-workflow.mmd) |
| 18 | Neo4j Relationships | [neo4j-schema.mmd](./diagrams/neo4j-schema.mmd) |
| 19 | MCP Architecture | [mcp-architecture.mmd](./diagrams/mcp-architecture.mmd) |
| 20 | Authentication Flow | [authn-flow.mmd](./diagrams/authn-flow.mmd) |
| 21 | Authorization Flow (RBAC) | [rbac-flow.mmd](./diagrams/rbac-flow.mmd) |
| 22 | Docker Architecture | [docker-architecture.mmd](./diagrams/docker-architecture.mmd) |
| 23 | Deployment Architecture | [deployment-architecture.mmd](./diagrams/deployment-architecture.mmd) |
| 24 | Request Sequence | [request-sequence.mmd](./diagrams/request-sequence.mmd) |
| 25 | Chat Request Lifecycle | [chat-lifecycle.mmd](./diagrams/chat-lifecycle.mmd) |
| 26 | Document Lifecycle | [document-lifecycle.mmd](./diagrams/document-lifecycle.mmd) |
| 27 | Evaluation Pipeline | [evaluation-pipeline.mmd](./diagrams/evaluation-pipeline.mmd) |
| 28 | Observability Pipeline | [observability-pipeline.mmd](./diagrams/observability-pipeline.mmd) |
| 29 | Logging Flow | [logging-flow.mmd](./diagrams/logging-flow.mmd) |
| 30 | Metrics Collection | [metrics-collection.mmd](./diagrams/metrics-collection.mmd) |
| 31 | OpenTelemetry Flow | [otel-collector-flow.mmd](./diagrams/otel-collector-flow.mmd) |
| 32 | End-to-End Request Flow | [end-to-end.mmd](./diagrams/end-to-end.mmd) |

## Why diagrams matter

Diagrams make the architecture legible for reviewers, newcomers, and interviewers:
every system boundary, data flow, and stage is visible — matching the implementation
one-to-one. Retrieval, reranking, embedding, GraphRAG, MCP, and observability are all
represented with actual source files.
