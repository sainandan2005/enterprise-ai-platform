# API Specification

**Project:** Enterprise AI Platform

**Version:** 1.0

**API Version:** v1

---

# 1. Overview

The Enterprise AI Platform exposes REST APIs for:

* Authentication
* Chat
* Document Management
* Retrieval
* Administration
* Evaluation
* System Monitoring

The API follows REST principles where appropriate.

All endpoints are versioned.

Base URL:

```text
/api/v1
```

---

# 2. Authentication

Authentication uses JWT.

Protected endpoints require:

```http
Authorization: Bearer <JWT>
```

---

# 3. Standard Response Format

## Success

```json
{
  "success": true,
  "data": {},
  "message": null
}
```

---

## Error

```json
{
  "success": false,
  "error": {
    "code": "VALIDATION_ERROR",
    "message": "Document format not supported."
  }
}
```

---

# 4. Authentication Endpoints

## Login

```http
POST /api/v1/auth/login
```

Purpose

Authenticate a user and issue a JWT.

---

## Refresh Token

```http
POST /api/v1/auth/refresh
```

Purpose

Issue a new access token.

---

## Logout

```http
POST /api/v1/auth/logout
```

Purpose

Invalidate the current session.

---

## Current User

```http
GET /api/v1/auth/me
```

Purpose

Return the authenticated user's profile.

---

# 5. Chat

## Chat

```http
POST /api/v1/chat
```

Purpose

Submit a user query.

The backend performs:

* Query classification
* Planning
* Tool routing
* Retrieval
* Response generation

---

## Streaming Chat

```http
POST /api/v1/chat/stream
```

Purpose

Return streamed responses.

---

## Conversation History

```http
GET /api/v1/chat/history
```

Purpose

Retrieve previous conversations.

---

## Delete Conversation

```http
DELETE /api/v1/chat/{conversation_id}
```

Purpose

Delete a conversation.

---

# 6. Documents

## Upload Document

```http
POST /api/v1/documents
```

Purpose

Upload a document for ingestion.

Supported formats:

* PDF
* DOCX
* Markdown
* TXT

---

## List Documents

```http
GET /api/v1/documents
```

Purpose

List uploaded documents.

---

## Get Document

```http
GET /api/v1/documents/{document_id}
```

Purpose

Retrieve document metadata.

---

## Delete Document

```http
DELETE /api/v1/documents/{document_id}
```

Purpose

Delete a document.

---

## Re-index Document

```http
POST /api/v1/documents/{document_id}/reindex
```

Purpose

Reprocess a document using the currently configured retrieval pipeline.

---

# 7. Retrieval

## Search

```http
POST /api/v1/retrieval/search
```

Purpose

Perform retrieval without generating an answer.

Useful for debugging and evaluation.

---

## Explain Retrieval

```http
GET /api/v1/retrieval/explain/{request_id}
```

Purpose

Return retrieval diagnostics.

Example information:

* Query rewriting
* Metadata filters
* Retrieved chunks
* Re-ranking scores
* Final context

---

# 8. SQL

## Execute SQL Tool

```http
POST /api/v1/sql/query
```

Purpose

Execute validated read-only SQL queries through the internal SQL tool.

This endpoint is intended for internal orchestration and administration.

---

## Database Health

```http
GET /api/v1/sql/health
```

Purpose

Return PostgreSQL health.

---

# 9. Graph

## Graph Search

```http
POST /api/v1/graph/search
```

Purpose

Execute relationship-based retrieval.

---

## Graph Health

```http
GET /api/v1/graph/health
```

Purpose

Return Neo4j health.

---

# 10. Evaluation

## Run Evaluation

```http
POST /api/v1/evaluation/run
```

Purpose

Execute the evaluation suite.

---

## Evaluation Results

```http
GET /api/v1/evaluation/results
```

Purpose

Return historical evaluation results.

---

## Benchmarks

```http
GET /api/v1/evaluation/benchmarks
```

Purpose

Retrieve benchmark reports.

---

# 11. Administration

## System Status

```http
GET /api/v1/admin/status
```

Purpose

Return overall system health.

---

## Collections

```http
GET /api/v1/admin/collections
```

Purpose

List Qdrant collections.

---

## Users

```http
GET /api/v1/admin/users
```

Purpose

List registered users.

---

## Logs

```http
GET /api/v1/admin/logs
```

Purpose

Retrieve structured logs.

---

# 12. Observability

## Metrics

```http
GET /api/v1/metrics
```

Purpose

Expose application metrics.

---

## Health

```http
GET /api/v1/health
```

Purpose

Return application health.

---

## Readiness

```http
GET /api/v1/ready
```

Purpose

Return readiness status.

---

## Liveness

```http
GET /api/v1/live
```

Purpose

Return liveness status.

---

# 13. Error Codes

Standard error codes include:

* VALIDATION_ERROR
* AUTHENTICATION_FAILED
* AUTHORIZATION_FAILED
* DOCUMENT_NOT_FOUND
* RETRIEVAL_FAILED
* RERANKING_FAILED
* DATABASE_ERROR
* GRAPH_ERROR
* LLM_ERROR
* INTERNAL_SERVER_ERROR

---

# 14. Versioning

All public endpoints are versioned.

Current version:

```text
v1
```

Breaking API changes require a new version.

---

# 15. API Design Principles

The API should:

* Be stateless.
* Return consistent response structures.
* Validate every request.
* Use appropriate HTTP status codes.
* Avoid exposing internal implementation details.
* Separate public endpoints from administrative endpoints.
* Keep AI orchestration behind stable API contracts.

The API is intentionally designed so that frontend applications, CLI tools, automated evaluation pipelines, and future MCP-compatible clients can interact with the platform through a consistent interface.
