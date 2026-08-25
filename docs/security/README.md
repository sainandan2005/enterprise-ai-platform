# Security Model

The platform secures every layer from credentials to retrieval context. The guiding
rule (SAD §34, NFR-011): **authorization happens before data reaches the LLM.**

## Authentication

- JWT access + refresh tokens (HS256), issued by `POST /api/v1/auth/login`
- bcrypt-hashed passwords; tokens carry `jti`, revocable via the `revoked_tokens` table
  (`POST /api/v1/auth/logout` revokes the current access token)
- Backend refuses to boot without `SECRET_KEY` — no insecure default

## Authorization (RBAC)

Roles: `Administrator`, `HR`, `Finance`, `Engineering`, `Employee`.
Route guards (`require_roles(...)`) protect admin/sql/verify endpoints; document
upload requires at least a non-Employee role.

## Metadata-based document security (FR-044)

Every chunk carries:
- `allowed_roles` — which roles may see it
- `security_level` → `security_rank` (Public 0, Internal 1, Confidential 2, Restricted 3)

The Qdrant filter applies **both** to every retrieval (semantic + keyword) before
ranking — unauthorized chunks never enter candidate lists, so they can't reach the
prompt. Role hierarchy bounds `security_rank` per role.

## Tool safety

- **SQL**: `validate_sql` rejects everything except a single `SELECT`/`WITH`; no
  multi-statement; LIMIT enforced. Never executes unvalidated LLM output.
- **Cypher**: `validate_cypher` rejects CREATE/SET/DELETE/DROP; read-only MATCH only.
- **Filesystem**: path traversal guard confines reads to `UPLOAD_DIR`.

## Prompt safety

- System prompt has a hallucination policy ("never invent facts; cite [Source N]").
- Retrieved context is deduped/trimmed before prompt construction (context engineering).
- Tool results are passed as structured sections, never as raw SQL/Cypher to the model.

## MCP security

- MCP tools resolve caller identity via `user_email` → platform user; unknown/missing
  users fall back to least-privilege **Employee** profile.
- Raw SQL tool requires Administrator role.
- No hardcoded administrator account inside MCP servers.

## Secrets management

- `GROQ_API_KEY`, `SECRET_KEY`, DB/Neo4j passwords live only in `.env` (gitignored).
- `.env.example` contains placeholders only — verified by repo secret scan.
- Demo accounts derive passwords from `SEED_DEFAULT_PASSWORD` per role; no shared
  hardcoded credential.

## Upload safety

- Extension whitelist (pdf/docx/md/markdown/txt), size limit (`MAX_UPLOAD_SIZE_MB`),
  integrity checks, SHA-256 checksum; corrupted files rejected before parsing.
