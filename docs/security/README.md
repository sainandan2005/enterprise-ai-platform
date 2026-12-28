# Security Model

The guiding rule (SAD §34, NFR-011) is **authorization happens before data reaches the
LLM**. Document retrieval implements that rule at the Qdrant query layer, and document
metadata endpoints mirror the same ACL. SQL validation was hardened into a tokenizer +
business-table allowlist. This is still a reference architecture — read
[Limitations § Security boundaries](../limitations.md#security-boundaries) before
treating any of this as a production security posture.

## Authentication

- JWT access + refresh tokens (HS256), issued by `POST /api/v1/auth/login`, with a
  `jti` claim on each token.
- bcrypt-hashed passwords. Access tokens expire after 60 minutes by default; refresh
  tokens after 7 days. There is no MFA, SSO/OIDC/SAML, account lockout, or rate
  limiting.
- **Refresh rotation.** `POST /api/v1/auth/refresh` checks the refresh `jti` against
  `revoked_tokens`, issues a new access + refresh pair, and records the old refresh
  `jti` as revoked in the same transaction. A replayed/consumed refresh token is
  rejected (401 `AUTHENTICATION_FAILED`; a concurrent race is caught by the
  `revoked_tokens` primary key).
- **Logout revokes both tokens when supplied.** `POST /api/v1/auth/logout` accepts an
  optional JSON body `{"refresh_token": "..."}` plus the Bearer access token; it
  revokes the presented access `jti` and, when provided, the refresh `jti`. It tolerates
  an expired access token when a valid refresh token is supplied, requires at least one
  valid token, and rejects tokens belonging to different users. The Next.js logout route
  sends the access cookie and the httpOnly refresh cookie to the backend, then clears
  both cookies.
- `SECRET_KEY` is required. Outside `APP_ENV=development` the backend refuses to boot
  without it; in the default development environment, token issuance and verification
  raise until it is set. Set a long random value in `.env`; never use the example.
- **Not revoked by password reset.** Resetting a user's password (admin endpoint) does
  not revoke that user's existing access/refresh tokens. There is no session listing or
  "revoke all sessions" operation.
- `verify/*` developer routes are **not mounted at all** outside
  `development`/`staging`/`test` (see [Verification endpoints](#verification-endpoints)).

## Authorization (RBAC)

Roles: `Administrator`, `HR`, `Finance`, `Engineering`, `Employee`.

Route guards (`require_roles(...)`) protect admin, evaluation, upload, delete,
reindex, raw-query, and verification endpoints. Representative rules:

| Surface | Allowed roles |
|---------|---------------|
| `/admin/*` (status, collections, users, logs) | Administrator (`/admin/roles` any authenticated user) |
| Upload `POST /documents` | Administrator, HR, Finance, Engineering (not Employee) |
| Delete / reindex document | Administrator |
| Raw SQL (`POST /sql/query` with `sql`) | **Administrator only** |
| Natural-language SQL (`POST /sql/query` with `question`) | Any authenticated user |
| Raw Cypher (`POST /graph/search` with `echo_cypher`) | Administrator |
| Natural-language graph search | Any authenticated user (ACL-scoped by template; only documents whose `allowed_roles` include the user's role and whose `security_rank` fits the role ceiling) |
| Evaluation run/results/benchmarks | Administrator or Engineering |
| `/verify/*` (mounted only when `APP_ENV` is development/staging/test) | Administrator |

`GET /api/v1/metrics` and the health/readiness endpoints are unauthenticated.

## Metadata-based document security (FR-044)

Every Qdrant chunk payload carries:

- `allowed_roles` — which roles may see it
- `security_level` and `security_rank` (Public 0, Internal 1, Confidential 2,
  Restricted 3)
- `department`, `country`, `document_id`, `chunk_id`, `parent_id`, `keywords`, …

`VectorStore._security_filter(user, extra_filters)` builds one Qdrant `must` filter:

- `allowed_roles` contains `user.role`
- `security_rank` is between 0 and the ceiling for that role: Employee 1, Engineering 1,
  Finance 2, HR 2, Administrator 3
- plus any caller-supplied metadata filters, which can only add conditions

The **same** filter is used for the semantic query and for the keyword/BM25 fetch in
hybrid retrieval, so unauthorized chunks never enter candidate lists, ranking, or the
prompt. There is no metadata bypass: **Administrator must also appear in
`allowed_roles`** to see a document through retrieval or metadata endpoints. All seeded
documents and default uploads include `Administrator`.

**Metadata endpoints enforce the same ACL.** `GET /documents` and
`GET /documents/{id}` apply both an `allowed_roles` match and the per-role
`security_rank` ceiling (`_can_view_document`). An empty `allowed_roles` list matches
no role (fail-closed), and non-Administrator callers no longer see documents merely
because the list query previously skipped them. The general-purpose
`is_chunk_authorized` helper still contains an Administrator break-glass branch for
non-Qdrant callers, but the retrieval filter and the document endpoints do not use it.

Limits of this control:

- It is document-level role filtering, not per-user or per-tenant. There is no
  multi-tenancy.
- Uploaders choose `allowed_roles` and `security_level`; labels are not validated by a
  policy layer. Every upload's `allowed_roles` always includes Administrator even if
  the explicit list omits it, because delete/reindex remain Administrator-only. The
  Documents UI shows those actions only to Administrators.
- SQL result rows are **not** role-scoped; natural-language GraphRAG is ACL-scoped
  through single-hop templates (raw Cypher is Administrator-only). See
  [Tool safety](#tool-safety).
- The filter does not cover the filesystem tool or the MCP SQL/Graph servers.

## Tool safety

- **SQL** (`SqlTool.validate_sql`) is now a **lexical tokenizer + allowlist**, not a
  simple regex. It requires a single `SELECT` (CTEs / `WITH` are rejected), parses
  `FROM`/`JOIN`/comma references at each nesting level, and allows only the business
  tables `departments`, `employees`, `projects`, `revenue`, `leave_balances` in schema
  `public`. It denies application/auth tables (`users`, `documents`, `conversations`,
  `messages`, `evaluation_runs`, `retrieval_traces`, `revoked_tokens`,
  `information_schema`, `pg_catalog`, `hashed_password`), rejects comments, multiple
  statements, backslash escapes, dollar-quoted strings, `INTO`, DML/DDL/locking/
  transaction keywords, and dangerous functions/identifier prefixes (`pg_*`, `lo_*`,
  `dblink*`, `advisory*`, `to_xml*`, plus an explicit denylist such as `set_config`,
  `pg_sleep`-family via the `pg_` prefix, and `query_to_xml`). `LIMIT` is appended when
  absent and clamped to `MAX_ROWS=200` (a larger value or `ALL` is replaced); `OFFSET`
  must be an integer literal; results are fetched with a 200-row cap.
  `discover_schema` is restricted to the same table allowlist.
  - **It is not a full SQL parser and not a database-enforced read-only role.** The
    lexical guard can reject valid SQL or miss a construct a parser would catch. Queries
    run as the application's database user, with no `statement_timeout`; a long-running
    query can occupy a worker. Rows inside the allowlisted business tables are not
    filtered by role. Add a read-only database role (and timeout) for any real
    deployment.
  - Raw SQL over REST is **Administrator-only**; natural-language SQL is available to
    any authenticated user and goes through the same guard.
- **Cypher:** natural-language GraphRAG does not execute LLM-written Cypher. The LLM
  plans a validated single-hop lookup; the backend runs a fixed parameterised template
  that always applies `$role IN r.allowed_roles AND r.security_rank <= $max_rank` and
  `LIMIT 25`. Edges without ACL properties fail closed. Raw Cypher
  (`GraphRAGTool.execute`) is Administrator-only in REST and MCP and remains regex-based
  (`validate_cypher`: `match`/`with`/`return` prefix; write keywords rejected; no
  enforced LIMIT). The Neo4j driver uses application credentials; use a read-only
  Neo4j role for any real deployment.
- **Filesystem** (`FilesystemTool._resolve`): resolves the candidate with `Path.resolve`
  and requires `candidate.is_relative_to(root)`, so `..` traversal and sibling names
  sharing the root's prefix (e.g. `uploads-private/`) are rejected. The upload root is
  still shared with no per-user ownership; the agent path lists filenames only, while
  the MCP filesystem server can read text up to 4,000 characters. Do not use
  `UPLOAD_DIR` for sensitive files.
- **Calculator**: restricted arithmetic evaluation (`safe_eval`); no code execution.

## Verification endpoints

The verify router is built by `build_router()`: when `APP_ENV` (trimmed, lowercased) is
not one of `development`, `staging`, `test`, the router is empty and the routes do not
exist (404). This is tested for `production`, `prod`, empty, `none`, and `qa`. When
mounted, all four routes require the Administrator role.

## Prompt safety

- The system prompt carries a hallucination policy: answer from evidence, cite
  `[Source N]`, say when evidence is insufficient.
- Retrieved context is deduplicated and trimmed before prompt construction; each
  source is labelled with title, source, section/page where known.
- Tool results are passed as formatted supplementary sections, not raw executable
  queries.
- **No defence against prompt injection.** Uploaded documents and tool output are
  untrusted text in the prompt; there is no instruction/data separation beyond the
  template, no content scanner, no PII redaction, and no output moderation.

## MCP security

The MCP servers are **stdio** processes for trusted local clients. They do not use
Bearer tokens and are not an HTTP surface.

- Each tool accepts `user_email`; `resolve_user` looks the email up in the primary
  database and uses that profile for downstream decisions. Unknown, missing, or
  inactive identities fall back to a least-privilege Employee profile
  (`mcp@internal`).
- Identity is **caller-asserted**. A local caller can claim any existing user's email,
  and the fallback is least privilege rather than denial. Do not expose the servers to
  untrusted callers.
- Raw SQL (`run_read_only_sql`) and raw Cypher (`run_read_only_cypher`) via MCP both
  require the resolved role to be Administrator — the same rule as the REST API.
  Natural-language graph search uses the resolved profile for ACL-scoped templates.
- `discover_schema` and the filesystem MCP tools take no user identity.
- No hardcoded administrator account is embedded in the MCP servers.

## Secrets management

- `LLM_API_KEY`, `SECRET_KEY`, `NEO4J_PASSWORD`, `SEED_DEFAULT_PASSWORD`, and database
  passwords live in `.env`, which is gitignored. `.env.example` contains placeholders
  only. The LLM endpoint and model (`LLM_BASE_URL`, `LLM_MODEL`) are configuration, not
  secrets, but are supplied through the same environment.
- **`LLM_API_KEY` has no default** and is required for LLM-backed features along with
  `LLM_BASE_URL` and `LLM_MODEL`; any OpenAI-compatible endpoint works. No vendor key,
  URL, or model is bundled with the repository, and no provider key is required for
  the hermetic test suite or CI.
- `SECRET_KEY` and `NEO4J_PASSWORD` have no production-usable defaults; Compose fails
  fast if `NEO4J_PASSWORD` is unset, and non-development boot fails without
  `SECRET_KEY`.
- **`SEED_DEFAULT_PASSWORD`:** required when `APP_ENV` is not `development`. In
  development, an unset value makes the seeder generate a random one-time password for
  newly created demo accounts and print it in the seed log. There is no repository
  placeholder fallback. Set your own value for stable demo credentials.
- Demo accounts derive `<base>-<role-lowercase>` passwords. **Re-running the seeder
  never resets existing users' passwords** — only newly created accounts get the
  current base. Rotate with the admin reset-password endpoint or recreate the account.
- Do not commit `.env`; do not use real company data in this demo stack.

## Upload safety

- Extension whitelist: `pdf`, `docx`, `md`, `markdown`, `txt`; unknown extensions are
  rejected.
- Size limit `MAX_UPLOAD_SIZE_MB` (default 20), enforced before ingestion and in the
  ingestion service.
- UTF-8 / PDF / DOCX parsing errors reject corrupt files; text is extracted before
  chunking.
- SHA-256 checksum and size are recorded on the document; uploads with identical
  content are **not** deduplicated (each upload gets a new document ID).
- Uploads are stored under `UPLOAD_DIR` as `<document_id>.<ext>` (shared root, no
  per-user partitioning). Deleting a document removes its metadata and Qdrant vectors
  but leaves the stored original file on disk. Malware scanning and content moderation
  are not implemented.

## Known gaps in one place

No multi-tenancy; caller-asserted MCP identity; SQL guard is lexical (not a parser, no
read-only DB role or `statement_timeout`); SQL rows are not role-scoped; natural-language
GraphRAG is ACL-scoped via single-hop templates (no aggregates/multi-hop, no node ACLs;
raw Cypher Administrator-only and regex-guarded); uploader-controlled document labels; password reset does not
revoke tokens; no prompt-injection or content defences; no rate limiting/lockout;
unauthenticated metrics; development credentials in Compose (localhost-bound, password
auth, pinned images). The rationale and "next" steps for each are in
[Limitations § Security boundaries](../limitations.md#security-boundaries).
