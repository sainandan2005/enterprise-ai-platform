# Deployment Guide

This guide covers running the reference stack locally with Docker Compose and running
the application processes outside Docker during development. Compose is a
**single-workstation, demo-oriented topology** — not a production deployment. See
[Limitations § Operations, persistence, and deployment](../limitations.md#operations-persistence-and-deployment).

## Docker Compose (recommended for a demo)

Prerequisites: Docker Desktop / Docker Engine with Compose v2, plus a base URL, API key,
and model ID for any OpenAI-compatible chat-completions endpoint. The first run builds
images and downloads BGE model weights into named volumes.

```bash
cp .env.example .env
# Edit .env: set LLM_BASE_URL, LLM_API_KEY, LLM_MODEL, SECRET_KEY, NEO4J_PASSWORD, SEED_DEFAULT_PASSWORD
docker compose up -d --build
docker compose ps
curl http://localhost:8000/api/v1/ready
```

`docker compose up -d` starts **10 containers** on one shared `eap` network. All
published ports are bound to `127.0.0.1`; images are pinned to specific tags (Qdrant
`v1.12.1` to match `qdrant-client==1.12.1`).

| Container | Host port(s) | Healthcheck / readiness |
|-----------|--------------|-------------------------|
| `postgres` | 5433 → 5432 | `pg_isready`; password auth via `scram-sha-256` (no `trust`) |
| `qdrant` | 6333, 6334 | HTTP probe of `/readyz` via bash `/dev/tcp` |
| `neo4j` | 7474, 7687 | HTTP `wget` against the browser port |
| `embedding-service` | 8001 | `GET /health` (model load can take a while on first boot; 60s start period) |
| `reranker-service` | 8002 | `GET /health` (60s start period) |
| `backend` | 8000 | asserts `"success":true` in `GET /api/v1/ready` (Postgres, Qdrant, Neo4j), not just `/health` |
| `frontend` | 3000 | `GET /login` via `wget` |
| `prometheus` | 9090 | `GET /-/healthy` |
| `grafana` | 3001 → 3000 | `GET /api/health` |
| `otel-collector` | 4318 | none defined in Compose |

Startup ordering: PostgreSQL, Qdrant, and Neo4j must be healthy; the embedding and
reranker services must be **healthy** (model loaded) before the backend starts;
`otel-collector` must be started. The backend then starts the seeder and uvicorn.
`frontend` waits for the backend to be healthy; `grafana` waits for Prometheus to be
healthy.

The backend container command is `python -m app.seed && uvicorn app.main:app ...`. The
seed step is idempotent: it creates missing demo users, inserts missing business rows
with `ON CONFLICT DO NOTHING`, MERGEs the Neo4j demo graph without deleting existing
data, and — because Compose now waits for Qdrant and the embedding service — chunks,
embeds, and indexes the eight sample documents into Qdrant. Re-runs skip documents
whose vectors are present and re-index missing ones. If a vector dependency is
unavailable (for example when running the seed outside Compose), the seeder prints a
skip message and leaves those documents `pending`; re-run `python -m app.seed` once the
services are healthy.

Check state:

```bash
docker compose ps
curl http://localhost:8000/api/v1/health
curl http://localhost:8000/api/v1/ready
```

## Local development (infra in Docker, app code local)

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

The backend reads `.env` from `backend/.env` or the repository root (`app/config.py`
uses `env_file=(".env", "../.env")`). `SECRET_KEY` must be set for auth and tests, and
`LLM_BASE_URL`, `LLM_API_KEY`, and `LLM_MODEL` must be set for LLM-backed features.
`scripts/dev-up.ps1` wraps these steps: it starts the infrastructure, waits for model
health, runs the seeder (including sample-document indexing), starts the backend and
frontend, and prints the correct `<SEED_DEFAULT_PASSWORD>-<role>` credential scheme.
The manual steps above remain the supported path if the helper is unavailable.

## Environment variables

See [`.env.example`](../../.env.example) for the full list and
[`backend/app/config.py`](../../backend/app/config.py) for the authoritative set of
settings the app reads. The critical ones:

| Variable | Required? | Notes |
|----------|-----------|-------|
| `LLM_BASE_URL` | Yes for LLM-backed features | Base URL of any OpenAI-compatible chat-completions endpoint. The client appends `/chat/completions`. **No default** vendor or URL. |
| `LLM_API_KEY` | Yes for LLM-backed features | Bearer API key sent to that endpoint. **No default.** |
| `LLM_MODEL` | Yes for LLM-backed features | Model ID sent with every request. **No default** model. |
| `SECRET_KEY` | Yes | JWT signing secret. Outside `APP_ENV=development` the backend refuses to boot without it; in development, token issuance fails until it is set. |
| `NEO4J_PASSWORD` | Yes | **Required.** Compose fails fast if unset — no default password is baked in. |
| `SEED_DEFAULT_PASSWORD` | Yes outside development | Base for demo account passwords: `<base>-<role-lowercase>`, e.g. `...-administrator`. In development an unset value generates a random one-time password for newly created accounts (printed in the seed log); outside development the seeder refuses to create users without it. Existing accounts are never reset by seeding. |
| `DATABASE_URL` | Optional | Defaults to `postgresql+asyncpg://eap:eap@localhost:5433/eap` for local runs; Compose overrides the host to `postgres:5432`. |
| `QDRANT_HOST`, `QDRANT_PORT`, `QDRANT_COLLECTION` | Optional | `localhost`/`6333`/`enterprise-documents` by default; Compose sets the host to `qdrant`. |
| `NEO4J_URI`, `NEO4J_USER` | Optional | `bolt://localhost:7687`, `neo4j`; Compose overrides the URI. |
| `EMBEDDING_SERVICE_URL`, `RERANKER_SERVICE_URL` | Optional | `http://localhost:8001`, `http://localhost:8002`; Compose points at the service names. |
| `POSTGRES_USER`, `POSTGRES_PASSWORD`, `POSTGRES_DB` | Optional | Default `eap`/`eap`/`eap` for local dev. Compose uses `POSTGRES_HOST_AUTH_METHOD=scram-sha-256` (password auth), not `trust`; change the defaults for any shared host. |
| `GRAFANA_USER`, `GRAFANA_PASSWORD` | Optional | Grafana admin credentials; Compose falls back to Grafana's default admin values when unset, so change them for any shared host. |
| `APP_ENV` | Optional | `development` default. `verify/*` routes are mounted only in development/staging/test (case-insensitive); anything else yields no routes. |
| `OTEL_EXPORTER_OTLP_ENDPOINT` | Optional in Compose | Compose sets it to `http://otel-collector:4318`; local default is `http://localhost:4318`. |
| `EVAL_JUDGE_ENABLED` | Optional | `false` by default. Enables the optional LLM-as-judge in evaluation; it never replaces deterministic scores. |
| `EVAL_JUDGE_MODEL` | Optional | Judge model id used when the judge is enabled. Defaults to `LLM_MODEL`; shares the configured endpoint and key. |

Retrieval, chunking, enhancement, context, upload, and observability knobs are
documented in `.env.example` and the [README](../../README.md#environment-variables).
`ENABLE_PARENT_CHILD` in `.env.example` is not read by the app.

### LLM provider configuration

The application is vendor-neutral. `backend/app/tools/llm.py` defines
`OpenAICompatibleLLM`, which calls `LLM_BASE_URL + /chat/completions` with a Bearer
`LLM_API_KEY` and the `LLM_MODEL` id. All three variables are required for LLM-backed
features and ship with no defaults; if any is missing, the client raises an `LLMError`
naming the unset variable (the app can still boot, but classification falls back to
keywords and answer generation/benchmark runs fail). No vendor-specific env names are
read. The optional judge shares the endpoint and key and may use a different model id
via `EVAL_JUDGE_MODEL` (defaults to `LLM_MODEL`).

The client retries HTTP 429 responses using provider hints (`Retry-After`,
`x-ratelimit-reset-tokens`) or a bounded backoff, and fails fast with an `LLMError` on
a daily-cap response instead of looping. No quota, pricing, or rate-limit plan is
assumed; a 429 contract is between you and your provider.

### Embedding dimension check

At startup the backend creates the Qdrant collection if needed and queries the
embedding service's `/health` for the true dimension of the loaded model, comparing it
with `EMBEDDING_DIMENSION` (384 for bge-small-en-v1.5). If the service reports a
different dimension, `Container.startup()` raises — but the FastAPI lifespan catches
and logs that error and continues serving. If the service is unreachable at startup
the check is skipped. Treat a mismatch as a deployment error: rebuild the collection
and reindex rather than relying on the process staying up.

## Data persistence

- PostgreSQL, Qdrant, and Neo4j data live in named volumes (`postgres-data`,
  `qdrant-data`, `neo4j-data`) and survive `docker compose down`.
- Model weights are cached in `embedding-cache` and `reranker-cache`.
- Prometheus and Grafana state live in `prometheus-data` / `grafana-data`.
- Backup is manual. Example for a named volume:

  ```bash
  docker run --rm -v <vol>:/data -v "$PWD":/backup alpine \
    tar czf /backup/<vol>.tgz -C /data .
  ```

- The Neo4j demo graph seed is **MERGE-only**: it matches existing demo nodes and
  relationships by natural key and creates only what is missing; it never deletes
  graph data.
- Document-derived GraphRAG extraction is opt-in with `GRAPH_EXTRACTION_ENABLED=true`
  (one LLM call per uploaded/reindexed chunk). It writes provenance edges in one Neo4j
  transaction; deletion removes the document's derived edges first. See
  [docs/graphrag.md](../graphrag.md).
- Uploaded originals live in the `UPLOAD_DIR` bind location (not a named volume in
  this Compose file). Deleting a document removes its metadata and vectors but leaves
  the stored original bytes on disk.

## Upgrading and schema changes

```bash
git pull
docker compose build backend frontend
docker compose up -d
```

There is **no migration tool** (no Alembic). Tables are created with SQLAlchemy
`create_all` plus idempotent business-table DDL at startup; a model change that alters
an existing table may require recreating the affected volume. Plan for that before
changing persistence models.

Document reindex (`POST /api/v1/documents/{id}/reindex`) replays the original bytes
stored under `UPLOAD_DIR`. It updates the existing document row in place: new vectors
are staged under a temporary ID, the old vectors are removed and the staged points
re-keyed to the real ID, and the version is bumped only on success. Failures before the
swap keep the old vectors; a failure after removal leaves the staged generation under
its staging ID for recovery (logged). It works for documents uploaded through the
API/UI; seeded documents have no stored original file and cannot be reindexed through
the endpoint — re-run the seeder instead. See
[Limitations § Documents and ingestion](../limitations.md#documents-and-ingestion).

## What this deployment is not

- No TLS/reverse proxy, no secrets manager, no resource limits, no autoscaling, no
  rolling updates, no Kubernetes/Helm manifests. Published ports are localhost-only.
- Development credentials remain in Compose (PostgreSQL `eap`/`eap`, Grafana fallback
  admin); change them for any shared host.
- No centralized log store, no trace backend (collector uses the debug exporter), no
  metrics from the AI services, no alerting (see
  [Observability](../../README.md#observability)).
- No production identity provider: local users and bcrypt only.
- No multi-tenancy. Run it on a trusted machine and use synthetic data.
