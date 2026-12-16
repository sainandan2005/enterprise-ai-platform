# Troubleshooting Guide

For the current-state gaps behind several of these items, see
[Limitations](../limitations.md).

## Docker daemon not running

```bash
docker info
# error: cannot connect to the Docker daemon
```

**Fix:** start Docker Desktop (or the Engine), wait until it is ready, re-run
`docker compose up -d`.

## Postgres auth fails for user "eap"

Compose uses `POSTGRES_HOST_AUTH_METHOD=scram-sha-256` (password auth), with the dev
defaults `POSTGRES_USER=eap`, `POSTGRES_PASSWORD=eap`, `POSTGRES_DB=eap`, and publishes
the database on `127.0.0.1:5433` only. If you changed credentials or have an existing
volume from an older `.env`, the container's role/password must match `.env`. For a
disposable local stack:

```bash
docker compose down -v          # WARNING: deletes local volumes/data
docker compose up -d
```

Or set the role password to match `.env` (the example below uses the dev default):

```bash
docker compose exec postgres psql -U eap -c "ALTER USER eap WITH PASSWORD 'eap';"
```

Never reuse these development credentials outside a trusted local machine. If a
connection is refused by host, remember the port binding is `127.0.0.1` only and not
available from other machines.

## Port 5432 or 5433 already in use

PostgreSQL is published on host port **5433** (`5433:5432`). `.env`'s default
`DATABASE_URL` therefore uses `localhost:5433`. If a native PostgreSQL occupies 5432,
that does not conflict with the container mapping; if 5433 is occupied, stop the other
service or change the host port in `docker-compose.yml` and `DATABASE_URL` together.

## Demo login fails ("Invalid email or password")

Demo passwords are `<SEED_DEFAULT_PASSWORD>-<role-lowercase>` — for example
`admin@corp.local` uses `<SEED_DEFAULT_PASSWORD>-administrator`. They are not a shared
static password. Check that:

1. `.env` has `SEED_DEFAULT_PASSWORD` set before the demo accounts were first created
   (existing accounts are never reset by later seed runs, so a changed value affects
   only newly created accounts);
2. the seeder ran (`docker compose logs backend | Select-String seed`, or run
   `docker compose exec backend python -m app.seed` from the repo root);
3. you restarted the backend after changing `.env` (settings are cached at startup);
4. you are using the role suffix, e.g. `-hr`, `-finance`, `-engineering`, `-employee`,
   not the display role name;
5. if `SEED_DEFAULT_PASSWORD` was unset in development when the accounts were created,
   the seeder generated a random one-time password and printed it in the backend log
   (`docker compose logs backend`): look for "generated a one-time development
   password".

The seeder **never resets existing users' passwords**, so re-running it will not
"heal" a changed `SEED_DEFAULT_PASSWORD`. Use the admin password-reset endpoint
(`POST /api/v1/admin/users/{id}/reset-password`) or remove/recreate the local database
volume if you need to start over. `scripts/dev-up.ps1` now prints the correct
`<SEED_DEFAULT_PASSWORD>-<role>` scheme.

## Document questions return no evidence / "No authorized documents matched"

The seeder indexes the eight sample documents into Qdrant when the embedding service
and Qdrant are reachable. If document questions return no evidence:

- check the backend seed log for "Sample documents indexed" vs. "indexing skipped" /
  "still pending"; if infra was unavailable, re-run the seeder:
  `docker compose exec backend python -m app.seed` (or `cd backend && python -m app.seed`);
- confirm Qdrant has points: `GET /api/v1/verify/qdrant` (Administrator, development)
  or `GET /api/v1/admin/collections`; and that `GET /api/v1/ready` is green;
- upload a document in **Documents** (or `POST /api/v1/documents`) as Administrator,
  HR, Finance, or Engineering; the upload is chunked, embedded, and upserted
  immediately;
- make sure the upload's `allowed_roles` includes your role (the default is uploader
  role + Administrator; an admin who wants employees to retrieve the document must
  pass explicit roles);
- remember that document list/get enforce the same role + security-level ACL as
  retrieval, and an empty `allowed_roles` list matches no role.

Seeded `seed-*` document rows cannot be reindexed because their original bytes are not
stored; re-run the seeder instead.

## Qdrant collection missing

The backend creates `enterprise-documents` on startup (`ensure_collection`). If it does
not appear, check backend logs for a Qdrant connection error, confirm `docker compose ps`
shows Qdrant healthy, and inspect `GET /api/v1/ready` or `GET /api/v1/admin/status` as
Administrator.

## Embedding / reranker model download is slow on first boot

The services pull BGE weights from Hugging Face on first start. Subsequent boots use the
cache volumes (`embedding-cache`, `reranker-cache`). Compose waits for both services to
be **healthy** before starting the backend (60s start period, 60 retries), so a cold
download can leave `embedding-service`/`reranker-service` in `starting` state for a
while. Watch
`docker compose logs -f embedding-service reranker-service`.

## Embedding dimension mismatch

At startup the backend compares `EMBEDDING_DIMENSION` with the dimension reported by
the embedding service. On mismatch it raises inside startup, but the FastAPI lifespan
catches and logs the error and keeps serving (readiness does not show the dimension).
If retrieval behaves oddly after a model change, look for "Embedding dimension
mismatch" in backend logs and rebuild the Qdrant collection/reindex with the correct
model. See
[Deployment § Embedding dimension check](../deployment/README.md#embedding-dimension-check).

## LLM 429 / rate limit

Rate limits depend on your provider and plan. `OpenAICompatibleLLM` retries transient
HTTP 429 responses up to four times, waiting for the delay named by `Retry-After` or
`x-ratelimit-reset-tokens` (or a bounded backoff when neither is present). If a 429
reports an exhausted daily cap, it fails fast with an `LLMError` instead of retrying —
check the backend log and your provider's usage dashboard. No tier, quota, or throttling
policy is assumed by the app. The live evaluation is the heaviest consumer — roughly
56k tokens and ~114 calls for a full run on the pinned reference stack — so size
`--repeats` against your own rates and limits.

## "LLM is not configured" / missing LLM settings

`LLM_BASE_URL`, `LLM_API_KEY`, and `LLM_MODEL` are all required for LLM-backed features
and have no defaults. The app can boot without them, but the first LLM call raises an
`LLMError` naming the missing variables; classification then falls back to keywords and
answer generation fails. Set all three in `.env` (any OpenAI-compatible
`/chat/completions` endpoint) and restart the backend. The optional judge uses the same
endpoint and key; `EVAL_JUDGE_MODEL` defaults to `LLM_MODEL`.

## Missing SECRET_KEY

Outside `APP_ENV=development`, the backend refuses to start without `SECRET_KEY`. In
the default development mode it starts, but auth endpoints raise
"SECRET_KEY is not configured" until it is set. Set a long random value in `.env` and
restart the backend. The same applies to pytest: auth-dependent integration/e2e tests
fail if `SECRET_KEY` is unset.

## SSE streaming returns nothing

`/chat/stream` needs the request to stay open for `text/event-stream`; ensure no proxy
buffers the response (`X-Accel-Buffering: no` is set by the backend). The stream emits a
`meta` event before any `delta`; an `error` event carries a message. Use `curl -N` when
testing from the command line.

## Reindex fails: "Original file is not stored"

Reindex replays the stored original bytes under `UPLOAD_DIR`. It works only for
documents uploaded through the API/UI. Seeded documents have no stored file — re-run
the seeder instead. A successful reindex keeps the same document ID and bumps the minor
version in place (staged vector swap); it no longer creates a duplicate row. Seeded
documents remain un-reindexable through the endpoint.

## Evaluation endpoint returns 403 or a run looks wrong

`/api/v1/evaluation/*` requires Administrator or Engineering. A live run needs the
configured LLM provider (`LLM_BASE_URL`, `LLM_API_KEY`, `LLM_MODEL`) and the benchmark's
8 `seed-*` documents indexed — the seeder now indexes them on a healthy stack (re-run it
if indexing was skipped). Note that the committed baseline was recorded on an earlier
provider/model stack and predates the latest metric/context-alignment fixes and the
provider-neutral config fields; it was not re-recorded, so a live run (especially on a
different endpoint/model) can differ or fail a config check for that reason; re-record
before gating on live numbers. The deterministic CI replay
(`python scripts/eval_gate.py --metrics-file tests/evaluation/baseline.json --check-only`)
is unaffected. See [Evaluation](../evaluation/README.md).

## MCP server fails to import / start

Run the server as a module from `backend/` so `app` is importable:

```bash
cd backend
python -m app.mcp.enterprise_rag_server
```

The MCP servers need the same environment as the backend (`DATABASE_URL`, Qdrant,
Neo4j, embedding/reranker URLs, `SECRET_KEY`, `LLM_BASE_URL`, `LLM_API_KEY`,
`LLM_MODEL`). They are stdio processes for trusted local clients; there is no
Bearer-token auth on MCP.

## Admin login succeeds but dashboard data is missing

- The Grafana datasource and starter dashboard are now provisioned from the mounted
  provisioning tree (`/etc/grafana/provisioning/dashboards`), using the stable
  `prometheus` datasource UID. If panels are empty, confirm Prometheus is healthy and
  its targets are up: it scrapes only the backend (`/api/v1/metrics`) and Qdrant, since
  the AI services expose no `/metrics` and no PostgreSQL/Neo4j exporters are included.
- Admin logs are an in-memory ring buffer (max 500 entries) and reset on restart; a
  LogTap mirrors application logs into it in addition to request access lines.
- There are no alerting rules or SLO dashboards. See
  [Observability](../../README.md#observability).
