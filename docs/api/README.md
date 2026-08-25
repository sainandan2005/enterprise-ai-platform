# API Reference

Base URL: `http://localhost:8000/api/v1`

All requests return the standard envelope: `{"success": bool, "data": ..., "message": null | str, "error": {code, message}}`.

## Authentication

| Endpoint | Method | Purpose | Returns |
|----------|--------|---------|---------|
| `/auth/login` | POST | Authenticate | `{access_token, refresh_token, user: {id, email, role, department}}` |
| `/auth/refresh` | POST | Exchange refresh token | `{access_token}` |
| `/auth/logout` | POST | Invalidate current access token | `{success: true}` |
| `/auth/me` | GET | Current user profile | `UserProfile` |

**Error codes**: `AUTHENTICATION_FAILED` (401) for wrong credentials/jwt, `AUTHORIZATION_FAILED` (403) for role issues.

---

## Chat

| Endpoint | Method | Purpose |
|----------|--------|---------|
| `/chat` | POST | Non-streaming conversational answer |
| `/chat/stream` | POST | SSE streaming responses |
| `/chat/history` | GET | Conversation list |
| `/chat/history/{id}` | GET | Conversation detail |
| `/chat/{conversation_id}` | DELETE | Delete conversation |

Request: `{ "message": "...", "conversation_id": null }` → JSON/SSE output.

---

## Documents

| Endpoint | Method | Purpose |
|----------|--------|---------|
| `/documents` | GET | List indexed documents (paginated) |
| `/documents` | POST | Upload document (multipart with `file`) |
| `/documents/{id}` | GET | Fetch single document |
| `/documents/{id}` | DELETE | Delete document + its vectors |
| `/documents/{id}/reindex` | POST | Reprocess/upload again (bumps version) |

Only Administrator/HR role can upload/delete; `allowed_roles` on metadata controls per-document access.

---

## Retrieval

| Endpoint | Method | Purpose |
|----------|--------|---------|
| `/retrieval/search` | POST | Semantic+keyword hybrid retrieval (no LLM) |
| `/retrieval/explain/{request_id}` | GET | Per-request pipeline trace for a specific call |

---

## SQL

| Endpoint | Method | Purpose |
|----------|--------|---------|
| `/sql/query` | POST | Run a validated SELECT (read-only) |
| `/sql/schema` | GET | Live schema discovery (tables/columns) |

Event: `DATABASE_QUERY{business_data}` logs entries into the collector with event name `DatabaseQuery`.

---

## Graph

| Endpoint | Method | Purpose |
|----------|--------|---------|
| `/graph/search` | POST | GraphRAG (text→Cypher→Neo4j) |
| `/graph/health` | GET | Neo4j health |

---

## Admin

| Endpoint | Method | Purpose |
|----------|--------|---------|
| `/admin/status` | GET | Component health matrix |
| `/admin/users` | GET | Users listing (admin only) |
| `/admin/roles` | GET | Current role list |

---

## Verification (developer debugging)

| Endpoint | Method | Purpose |
|----------|--------|---------|
| `/verify/documents/{id}/chunks` | GET | Chunk metadata per document |
| `/verify/documents/{id}/embedding` | GET | Verify vectors exist |
| `/verify/qdrant` | GET | Qdrant collection live state |
| `/verify/embedding-service` | GET | Embedding service health |

All verify endpoints require Administrator role (post-audit).

---

## System

| Endpoint | Method | Purpose |
|----------|--------|---------|
| `/health` | GET | Liveness |
| `/ready` | GET | Readiness + dependency checks |
| `/live` | GET | Support liveness variant |
| `/metrics` | GET | Prometheus format metrics |

---

## Developer-only debugging endpoints

`/verify/documents/{document_id}/chunks` — returns chunk text & metadata.
`/verify/documents/{document_id}/embedding` — embedding existence & dim check.
`/verify/qdrant` — collection stats.
`/verify/embedding-service` — BGE embedding service round-trip.

> The verify* endpoints are intentionally restricted to **Administrator** (they were updated after the audit to honor the spec).
