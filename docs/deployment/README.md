# Deployment Guide

## Docker Compose (recommended)

```bash
cp .env.example .env      # set GROQ_API_KEY + SECRET_KEY
docker compose up -d      # add --build on first run
```

Starts 10 containers on one shared network:

| Container | Port | Healthcheck |
|-----------|------|-------------|
| postgres | 5432 (5433 in dev `.env`) | `pg_isready` |
| qdrant | 6333 / 6334 | service probe |
| neo4j | 7474 / 7687 | browser reachable |
| embedding-service | 8001 | `/health` |
| reranker-service | 8002 | `/health` |
| backend | 8000 | `/api/v1/health` |
| frontend | 3000 | next start |
| prometheus | 9090 | `/-/ready` |
| grafana | 3001 | `/api/health` |
| otel-collector | 4318 | collector |

Startup order: datastores → AI services → backend → frontend, each waiting on its
`depends_on` health condition. Check state:

```bash
docker compose ps
curl http://localhost:8000/api/v1/health
```

## Local development (no containers for app code)

Infra containers + local processes:

```bash
docker compose up -d postgres qdrant neo4j embedding-service reranker-service
cd backend && pip install -r requirements.txt && python -m uvicorn app.main:app --reload --port 8000
cd frontend && npm install && npm run dev
```

## Environment variables

See [`.env.example`](../../.env.example). The critical ones:

- `GROQ_API_KEY` — required; obtain at https://console.groq.com/keys
- `LLM_BASE_URL` — optional; OpenAI-compatible chat-completions base URL, defaulting to Groq (`https://api.groq.com/openai/v1`). Set it to route through another compatible provider; `GROQ_MODEL` and `GROQ_API_KEY` hold that provider's model and key.
- `SECRET_KEY` — required for JWT; backend refuses to boot without it
- `NEO4J_PASSWORD` — **required**; compose fails fast if unset (no default password is baked in)
- `SEED_DEFAULT_PASSWORD` — required for demo accounts; seeded logins are `<base>-<role>` (e.g. `...-administrator`)
- `GROQ_MODEL` — defaults to `openai/gpt-oss-120b`
- `DATABASE_URL` — defaults to `postgresql+asyncpg://eap:eap@localhost:5433/eap`
- `QDRANT_HOST`, `NEO4J_URI`, `EMBEDDING_SERVICE_URL`, `RERANKER_SERVICE_URL`

The backend also validates the embedding dimension at startup: if the
embedding service reports a dimension different from `EMBEDDING_DIMENSION`,
startup fails with an explicit error (this prevents silently corrupting the
vector collection after a model change).

## Data persistence

- PostgreSQL, Qdrant, Neo4j data live in named volumes (`postgres-data`, `qdrant-data`, `neo4j-data`) — survive `docker compose down`
- Model weights cached in `embedding-cache` / `reranker-cache` volumes
- Back up volumes with `docker run --rm -v <vol>:/data -v $PWD:/backup alpine tar czf /backup/<vol>.tgz -C /data .`

## Upgrading

```bash
git pull
docker compose build backend frontend
docker compose up -d
```

On reindex you can bump a document's version via `POST /api/v1/documents/{id}/reindex`.
