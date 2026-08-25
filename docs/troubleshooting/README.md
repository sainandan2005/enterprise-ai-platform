# Troubleshooting Guide

## Docker daemon not running

```bash
docker info
# error: cannot connect to the Docker daemon
```
**Fix**: start Docker Desktop, wait for the whale icon, re-run `docker compose up -d`.

## Backend can't reach Postgres (auth failed for user "eap")

On first boot the container's postgres user/password must match `.env`:
```bash
docker compose exec postgres psql -U eap -c "ALTER USER eap WITH PASSWORD 'eap';"
```

## Port 5432 already in use (Windows native Postgres)

The repo runs the container DB on **5433** for development; the compose port is 5432.
If a native Postgres occupies 5432, either stop it or keep using 5433 via `.env`.

## Neo4j password mismatch

`NEO4J_PASSWORD` must match the container env or the client gets `InvalidCredentials`.
Reset: `docker compose exec neo4j bin/neo4j-admin set-initial-password <pw>`.

## Qdrant collection missing

Backend auto-creates `enterprise-documents` on startup (`ensure_collection`).
If it doesn't appear: check `GET /api/v1/verify/qdrant`.

## Embedding / reranker model download is slow on first boot

The services pull BGE weights from Hugging Face on first start. Patience — subsequent boots use the cache volume. Check `docker compose logs embedding-service`.

## Groq 429 / rate limit

Free-tier keys have low RPM. Retry after backoff; check `LLMError` in backend logs. Set `GROQ_MODEL` to a faster model if needed.

## Missing SECRET_KEY

Backend refuses to start if `SECRET_KEY` is unset (security-by-default). Set a long random string in `.env`.

## SSE streaming returns nothing

`/chat/stream` needs `Accept: text/event-stream`; ensure no proxy buffers (`X-Accel-Buffering: no` is set).

## Reindex fails "Original file not stored"

The reindex endpoint replays the stored upload — files are kept under `UPLOAD_DIR`. If missing, upload the document again.
