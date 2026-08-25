# Documentation

Welcome. This suite augments rather than duplicates `../specs/`. Read this first.

| Section | Purpose |
|---|---|
| [Overview](#overview) | The platform in 5 minutes |
| [Architecture](./architecture/) | From user request to final answer |
| [Deployment](./deployment/) | Docker Compose, env vars, startup, troubleshooting |
| [Development](./development/) | Onboarding, coding standards, integration patterns |
| [API](./api/) | Human-readable reference for `/api/v1` |
| [Security](./security/) | Auth, authz, metadata filtering, validation |
| [Evaluation](./evaluation/) | Benchmarks, metrics, runs |
| [Troubleshooting](./troubleshooting/) | Common operational issues + fixes |
| [FAQ](./faq/) | Answers to common platform questions |
| [Portfolio](./portfolio/) | Executive summary, pitch deck, interview guide, demo script |

> Specifications (`../specs/`) remain the source of truth. These guides explain *how* to use the platform; if anything contradicts the specs, the specs win.

## Overview

**Enterprise AI Platform v1.0** is a production-style AI system that answers
questions from enterprise knowledge — documents, databases, and relationship graphs.
It ships as a composition:

- **Backend** (`backend/`): FastAPI + Pydantic + LangGraph + OpenTelemetry
- **Frontend** (`frontend/`): Next.js + React + Tailwind + Radix
- **Stores**: PostgreSQL (business), Qdrant (vector), Neo4j (graph)
- **AI services**: embedding-service (BGE embeddings), reranker-service (BGE reranking), Groq for LLM/answers
- **Observability**: Prometheus + Grafana + Jaeger
- **Tooling**: MCP (FastMCP) for tool integrations

## What's in the box

The platform is fully containerized. Run `docker compose up -d` from the repository
root — the backend, frontend, postgres, qdrant, neo4j, embedding-service, and
reranker-service all come up automatically. `docker compose logs` is your dashboard.
