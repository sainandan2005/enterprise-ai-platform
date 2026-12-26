# API Reference

Base URL: `http://localhost:8000/api/v1` — interactive OpenAPI docs at
<http://localhost:8000/docs>.

All JSON endpoints return the standard envelope:

```json
{"success": true, "data": {}, "message": null, "error": null}
```

Errors use `{"success": false, "error": {"code": "...", "message": "..."}}` (for
example `AUTHENTICATION_FAILED` 401, `AUTHORIZATION_FAILED` 403, `VALIDATION_ERROR`
422, `NOT_FOUND` 404). SSE responses (`/chat/stream`) are event streams, not the
envelope.

Authentication: send `Authorization: Bearer <access_token>` on protected routes.
Details and role rules are in [Security](../security/README.md).

---

## Authentication

| Endpoint | Method | Auth | Purpose |
|----------|--------|------|---------|
| `/auth/login` | POST | none | `{email, password}` → `{access_token, refresh_token, user: UserProfile}` |
| `/auth/refresh` | POST | none | `{refresh_token}` → new `{access_token, refresh_token}`; the old refresh `jti` is consumed and reuse returns 401 |
| `/auth/logout` | POST | Bearer access and/or refresh token | Revoke the presented access token's `jti` and, when supplied in the optional body `{"refresh_token": "..."}`, the refresh token's `jti`; at least one valid token is required |
| `/auth/me` | GET | Bearer | Current user profile |

Demo users are seeded with passwords `<SEED_DEFAULT_PASSWORD>-<role-lowercase>`
(see [Quickstart](../../README.md#quickstart)). The seeder never resets an existing
account's password; if `SEED_DEFAULT_PASSWORD` is unset in development, a random
one-time password for newly created accounts is printed in the seed log.

---

## Chat

| Endpoint | Method | Purpose |
|----------|--------|---------|
| `/chat` | POST | Non-streaming answer. Body: `{ "message": "...", "conversation_id": null }` |
| `/chat/stream` | POST | SSE stream: `meta`, `delta`, `error`, `done` events |
| `/chat/history` | GET | List the caller's conversations (newest first) |
| `/chat/history/{conversation_id}` | GET | Messages in one conversation (owner only) |
| `/chat/{conversation_id}` | DELETE | Delete a conversation and its messages (owner only) |

The non-streaming response `data` is `{answer, citations[], conversation_id,
request_id, tools_used[], classification}`. The stream's `meta` event carries
`conversation_id`, `request_id`, `classification`, `tools_used`, and `citations`.

Conversation history is stored for viewing and deletion only; prior turns are **not**
provided to the model as memory. `conversation_id` groups messages.

---

## Documents

| Endpoint | Method | Auth | Purpose |
|----------|--------|------|---------|
| `/documents` | GET | Bearer | List documents allowed by the caller's role **and** security-level ceiling (same ACL as Qdrant; not paginated) |
| `/documents` | POST | Administrator, HR, Finance, Engineering | Ingest a document (multipart) |
| `/documents/{id}` | GET | Bearer (same role + security-level ACL) | Fetch one document's metadata |
| `/documents/{id}` | DELETE | Administrator | Delete metadata and its Qdrant vectors |
| `/documents/{id}/reindex` | POST | Administrator | Re-ingest the stored original file into the **same** document row (in-place, staged vector swap, version bumped only on success) |

Upload form fields: `file` (required), `title`, `department` (default `Engineering`),
`country` (default `US`), `security_level` (default `Internal`), `allowed_roles`
(comma-separated). If `allowed_roles` is omitted it defaults to the uploader's role
plus `Administrator`. Supported extensions: `pdf`, `docx`, `md`, `markdown`, `txt`;
default size limit 20 MB. An empty `allowed_roles` list matches no role (fail-closed);
Administrator must be listed in `allowed_roles` to see the document. Reindex requires
the original bytes in `UPLOAD_DIR`; it fails for seeded documents (no stored file —
re-run the seeder instead). A successful reindex keeps the same ID and bumps the minor
version; new vectors are staged under a temporary ID and swapped in, with failures
before the swap preserving the old vectors. See
[Limitations](../limitations.md#documents-and-ingestion) for the post-swap recovery edge.

---

## Retrieval

| Endpoint | Method | Purpose |
|----------|--------|---------|
| `/retrieval/search` | POST | Retrieval without answer generation. Body: `{query, top_k?, strategy?, filters?}`; `strategy` is `vector` or `hybrid` (default from config) |
| `/retrieval/explain/{request_id}` | GET | Stored pipeline trace: strategy, filters, enhancement stages, rerank info, candidates |

Retrieval applies the caller's role and security-level filter inside Qdrant; caller
filters can only further restrict. A trace is written by the retrieval pipeline (for
example as part of a chat request or a `/retrieval/search` call).

---

## SQL

| Endpoint | Method | Purpose |
|----------|--------|---------|
| `/sql/query` | POST | `{question}` → natural-language SQL (any authenticated user, guarded); or `{sql}` → raw validated SELECT (**Administrator only**) |
| `/sql/schema` | GET | Live schema discovery, restricted to the allowlisted business tables |
| `/sql/health` | GET | PostgreSQL connectivity check |

Queries pass a tokenizer-based guard: a single `SELECT` (CTEs/`WITH` rejected),
allowlisted tables only (`departments`, `employees`, `projects`, `revenue`,
`leave_balances` in `public`), application/auth tables and system catalogs denied,
comments/multiple statements/`INTO`/DML/DDL/locking and dangerous functions rejected,
and `LIMIT` clamped to 200 (appended when absent; larger values or `ALL` replaced).
Results are fetched with a 200-row cap. This is a lexical guard, not a full SQL parser
or a database-enforced read-only role; there is no `statement_timeout`. See
[Limitations](../limitations.md#security-boundaries).

---

## Graph

| Endpoint | Method | Purpose |
|----------|--------|---------|
| `/graph/search` | POST | `{query}` → ACL-scoped single-hop template lookup over Neo4j (LLM plans; backend builds Cypher); `{query, echo_cypher}` → raw Cypher (Administrator only) |
| `/graph/health` | GET | Neo4j connectivity check |

Natural-language lookup returns a validated plan (allowed relationship types, named
entity, direction); the backend builds a parameterised Cypher template that always
applies the caller's `allowed_roles` + `security_rank` predicates and `LIMIT 25`.
Raw Cypher uses the regex guard (`MATCH`/`WITH`/`RETURN` prefix; write keywords
rejected) and is Administrator-only.

---

## Evaluation

| Endpoint | Method | Auth | Purpose |
|----------|--------|------|---------|
| `/evaluation/run` | POST | Administrator, Engineering | Run the benchmark. Body: `{name, k?, config_overrides?}` |
| `/evaluation/results` | GET | Administrator, Engineering | Latest 50 evaluation runs with metrics and config |
| `/evaluation/benchmarks` | GET | Administrator, Engineering | Comparative per-configuration view |

A run executes the 57-question dataset against the live configured stack (a configured
LLM provider is required: `LLM_BASE_URL`, `LLM_API_KEY`, `LLM_MODEL`) and persists the
run to PostgreSQL, including the generation model and endpoint in its config snapshot.
The committed baseline was re-recorded on 2026-12-17 with `--repeats 2` on the
configured stack after the metric/context-alignment and provider-neutral config
changes; a run on a different endpoint, model, dataset, or retrieval configuration is
expected to fail the config check until the baseline is re-recorded there. See
[Evaluation](../evaluation/README.md). This is separate from the CI baseline replay,
which uses `backend/scripts/eval_gate.py`.

---

## Admin

| Endpoint | Method | Auth | Purpose |
|----------|--------|------|---------|
| `/admin/status` | GET | Administrator | Component matrix: PostgreSQL, Qdrant, Neo4j, embedding/reranker services |
| `/admin/collections` | GET | Administrator | Qdrant collections with point counts |
| `/admin/users` | GET | Administrator | List users |
| `/admin/users` | POST | Administrator | Create a user (`UserCreate`) |
| `/admin/users/{user_id}` | PATCH | Administrator | Update user fields (`UserUpdate`) |
| `/admin/users/{user_id}/reset-password` | POST | Administrator | Set a new password (`PasswordReset`) |
| `/admin/logs` | GET | Administrator | Recent structured logs from the in-memory ring buffer; optional `?level=` filter |
| `/admin/roles` | GET | Bearer | Available role names |

The admin console supports user management (list, create, edit, reset password), with
modal errors surfaced in the UI; there is no delete-user endpoint. Password reset does
not revoke that user's existing tokens. Logs are in-memory (max 500 entries, last 200
returned; application logs are mirrored by a LogTap handler) and are lost on restart.

---

## Verification (developer debugging)

Mounted only when `APP_ENV` is `development`, `staging`, or `test` (trimmed,
case-insensitive). Any other value — including `production` and unknown values — yields
an empty router, so the routes return 404. When mounted, all require Administrator.

| Endpoint | Method | Purpose |
|----------|--------|---------|
| `/verify/documents/{id}/chunks` | GET | Chunk metadata stored in Qdrant for a document (`?verbose=true` includes text/keywords) |
| `/verify/documents/{id}/embedding` | GET | Verify vectors exist and report dimensions |
| `/verify/qdrant` | GET | Qdrant collection existence and stats |
| `/verify/embedding-service` | GET | Round-trip embed through the embedding service, with normalization check |

---

## System

| Endpoint | Method | Auth | Purpose |
|----------|--------|------|---------|
| `/health` | GET | none | Liveness (`{status: "ok", service: "backend"}`) |
| `/ready` | GET | none | Readiness: PostgreSQL, Qdrant, Neo4j checks; `success` is false when any check is not ok |
| `/live` | GET | none | Liveness alias (the Compose healthcheck uses `/ready` instead) |
| `/metrics` | GET | none | Prometheus text metrics |

`/health`, `/live`, and `/metrics` are public. Do not expose them beyond a trusted
network without a proxy.
