# Limitations and Non-Goals

This page is the honest edge of the project. Enterprise AI Platform is a **reference
architecture and portfolio project**, not a production-hardened product. It is built
to demonstrate architecture, evaluation discipline, and full-stack delivery — and to
make its trade-offs inspectable. Everything below describes the code at this commit.

If a limitation is listed here, it is not a claim that the feature is secretly handled
elsewhere. Where a limitation is a bug or unfinished wiring rather than a deliberate
trade-off, it says so.

Related reading: [`README.md`](../README.md) ·
[`docs/evaluation/README.md`](./evaluation/README.md) ·
[`docs/security/README.md`](./security/README.md) ·
[`docs/development/implementation-notes.md`](./development/implementation-notes.md).

## Scope and non-goals

The target deployment is a **single workstation or demo host** running Docker Compose
for one synthetic organisation. The project deliberately does not attempt:

- **Multi-tenancy.** There is no tenant key, tenant-aware schema, or request-level
  tenant isolation. All data belongs to one organisation.
- **Production identity federation.** There is no SSO/OIDC/SAML, MFA, SCIM, or
  directory sync; users are local rows with bcrypt hashes. There is no per-user ACL;
  document access is controlled by role-based metadata (`allowed_roles`,
  `security_level`).
- **A hardened security boundary.** The SQL guard is a lexical allowlist, the Cypher
  guard is regex-based, and filesystem reads rely on resolved path containment — all
  application-level checks. They are not substitutes for database-enforced read-only
  roles, network isolation, or a sandbox.
- **A production operations story.** No Kubernetes/Helm, no database migrations tool,
  no blue/green or rolling deploys, no centralized log store, no trace backend, no
  alerting/SLOs, no backup automation.
- **A managed or horizontally scaled inference service.** BGE embedding and reranker
  models run as single FastAPI containers on CPU by default, loaded at boot.
- **General-purpose assistant behaviour.** The agent is a fixed classifier + plan map
  over five tools. It is not an open-ended planner, it cannot browse the web, and it
  does not learn from feedback.
- **A production-grade evaluation claim.** The benchmark is a small, self-authored
  dataset intended to compare configurations, not a public leaderboard or a guarantee
  of answer quality.

## Seeding and demo data

- **Seeding is best-effort when infrastructure is not ready.** `python -m app.seed`
  creates missing demo users and business rows, and chunks/embeds/indexes the eight
  sample documents into Qdrant when the embedding service and Qdrant are reachable. It
  does not seed Neo4j; the graph starts empty. If either vector dependency is unavailable
  it prints a skip message and leaves those documents `pending`; the backend still
  starts. Re-run `python -m app.seed` (or `docker compose exec backend python -m
  app.seed`) once the services are healthy — it indexes pending documents and
  re-indexes any whose vectors are missing, skipping documents that are already up to
  date. Compose now waits for the embedding and reranker healthchecks before starting
  the backend, so the normal `docker compose up -d` path performs the index step.
- **Existing demo passwords are never reset by seeding.** A seed run creates only
  missing users; it does not modify existing accounts or their password hashes.
  Changing `SEED_DEFAULT_PASSWORD` therefore affects newly created accounts only. To
  rotate a demo password, use the admin password-reset endpoint or remove/recreate the
  account (or the local database volume).
- **`SEED_DEFAULT_PASSWORD` is required outside development.** In `APP_ENV=development`
  an unset value makes the seeder generate a random one-time password for newly created
  demo accounts and print it in the seed log; in every other environment the seeder
  refuses to create users without a configured value. Set it in `.env` for stable
  credentials.
- **Seeded documents cannot be reindexed through the API endpoint.** Reindex replays
  the original bytes stored under `UPLOAD_DIR`; seed-created documents are indexed
  directly from `SAMPLE_DOCUMENTS` and have no stored file, so
  `POST /api/v1/documents/{id}/reindex` returns "Original file is not stored". Re-run
  the seeder instead.
- **The graph starts empty and has no demo seed.** There is no hardcoded org chart;
  relationship questions need documents uploaded/reindexed with
  `GRAPH_EXTRACTION_ENABLED=true` (or the opt-in demo corpus under
  `app/graph/demo_docs/`). Neo4j data is not part of the business/demo seed.
- **Document-derived GraphRAG is opt-in and bounded.** With
  `GRAPH_EXTRACTION_ENABLED=true`, upload/reindex extracts a fixed ontology from each
  chunk with verbatim evidence and writes derived edges carrying document/chunk
  provenance. With the default `false`, uploads never touch Neo4j. Extraction costs one
  LLM call per chunk, is best-effort (a graph failure leaves the document indexed;
  reindex retries), uses exact-name entity resolution, and does not create graph
  citations. See
  [docs/graphrag.md](graphrag.md).
- **Demo data is synthetic.** Names, revenue figures, leave balances, policies, and
  the org graph are invented for demonstration; do not load real company data into
  this stack.

**Next:** surface pending/failed sample-document status in the admin UI and add a
one-command re-index for seeded documents without re-running the whole seeder.

## Documents and ingestion

- **Reindex is in-place and staged, with one recovery edge.** `POST
  /api/v1/documents/{id}/reindex` embeds the new chunks under a temporary staging
  document ID while the old vectors stay live, removes the old vectors, re-keys the
  staged points to the real document ID (one retry), and only then updates the existing
  `Document` row — same row, same ID, version bumped only on success. Failures before
  the vector swap preserve the old vectors and the old row. If a failure happens after
  the old vectors have been removed, the staged generation is kept under its staging
  document ID and the failure is logged for recovery rather than automatically rolled
  back; the previous DB row is retained.
- **Uploads are not deduplicated.** Every upload gets a unique document ID; the SHA-256
  checksum is recorded but not used to detect duplicates.
- **Document chapters/labels are uploader-chosen.** `security_level`, `department`, and
  `allowed_roles` are form fields; there is no approval or policy check. Every upload
  always includes Administrator in `allowed_roles` (the uploader cannot exclude it),
  and defaults to the uploader's role plus Administrator.
- **No malware scanning, content moderation, or PII redaction** on upload. Extensions,
  size, non-empty content, and parseability are the validation boundary.
- **Original bytes are stored in a flat shared directory** (`UPLOAD_DIR/<id>.<ext>`);
  there is no per-user partition, encryption at rest, or lifecycle cleanup for uploads
  (deleting a document removes its Qdrant vectors and metadata row but does not remove
  the stored original file).
- **The upload/list endpoints are not paginated.** `GET /documents` returns every
  document visible to the caller's role.

**Next:** add a dedupe/retention policy, ownership-aware storage, content scanning,
and automated recovery for the post-swap reindex edge.

## Retrieval and ranking

- **Parent–child retrieval is currently ineffective.** The recursive chunker builds
  "parent" blocks that already fit within `CHUNK_SIZE` (512 tokens by default), then
  emits exactly one child per parent, with the child text equal to the parent text.
  `fetch_parent_texts` joins children sharing a `parent_id`, which therefore returns
  the same content that was already retrieved. The plumbing (`parent_id` payload,
  parent lookup in the pipeline, context injection) exists and is tested for shape,
  but no extra context is gained. `ENABLE_PARENT_CHILD` in `.env.example` is not read
  by the application.
- **Only two strategies exist: `vector` and `hybrid`.** BM25 is implemented inside the
  hybrid strategy and is not selectable as a standalone "keyword" strategy. Setting
  `RETRIEVAL_STRATEGY=keyword` raises a validation error.
- **Hybrid lexical recall is bounded by the keyword fetch limit.** BM25 ranks chunks
  whose `keywords` payload intersects the query tokens, fetched with `limit=top_n`
  (default 50). There is no exhaustive lexical index or paginated scan; a term that
  appears only in chunks outside that fetch is invisible to the lexical side.
- **Fusion is uncalibrated by design.** Hybrid combines ranks with weighted RRF
  (`semantic_weight=0.7`, `keyword_weight=0.3`), so scores are RRF contributions, not
  cosine similarities. `SIMILARITY_THRESHOLD` is compared against that fused score in
  hybrid mode and against cosine similarity in vector mode; a non-zero threshold tuned
  for one strategy is not meaningful for the other. The default is `0.0` (off).
- **Query enhancement is off by default.** Rewrite, expansion, multi-query, and HyDE
  are implemented and independently toggleable, but each adds LLM calls and latency.
  Out of the box the pipeline is "plain hybrid retrieval", which is what the recorded
  baseline measures.
- **Reranking depends on a live model service.** With `RERANKER_ENABLED=true` (the
  default) a reranker failure raises and surfaces as a tool error / failed retrieval
  rather than silently degrading to unranked results. The reranker can be disabled
  explicitly; there is no built-in fallback model.
- **Embeddings are pinned to BGE-small-en-v1.5 (384 dimensions).** The backend checks
  the dimension reported by the embedding service at startup when reachable and logs
  an error on mismatch, but the check does not abort the process and does not protect
  against a same-dimension model swap. Changing the embedding model requires a
  deliberate reindex and baseline refresh; the vector collection is not migrated.
- **Chunking is recursive token chunking only.** Semantic and code-aware chunking are
  future work. Chunk boundaries are token windows with paragraph/heading awareness,
  not layout-aware for tables or forms.
- **Retrieval explanation is per-query, not per-answer.** `RetrievalTrace` is written by
  the retrieval pipeline and can be read via
  `GET /api/v1/retrieval/explain/{request_id}`. It covers retrieval, enhancement, and
  rerank metadata — not the classifier's prompt or the final answer prompt.

**Next:** make parents meaningfully larger than children, add a standalone lexical
strategy if the interface proves worth generalising, and add index-rebuild tooling for
embedding-model changes.

## Conversation and agent behaviour

- **There is no conversation memory.** The chat endpoints persist user and assistant
  messages, scope them to the owner, and expose list/read/delete history endpoints, but
  the agent never reads prior turns. `conversation_id` groups stored messages; it does
  not feed context into classification, retrieval, or generation. Follow-up questions
  such as "and for Finance?" are answered without the previous turn.
- **Classification is a single LLM call with a keyword fallback.** The model returns
  one of six categories; if the call fails, a small keyword heuristic decides. The
  plan is a fixed map from category to tools. There is no learned planner, no dynamic
  multi-step reasoning, and no reflection loop. The LangGraph shape is
  classify → plan → execute → aggregate for non-streaming; streaming bypasses
  `aggregate` and streams the final answer directly.
- **The retry is inside tool execution, not a graph edge.** Each tool is attempted
  once and retried once for transient failures; deterministic validation errors fail
  fast. The graph itself has no retry/cycle.
- **`general_conversation` calls no tools.** Greetings get a plain model response with
  no retrieval.
- **The filesystem tool in the agent only lists filenames.** It does not read file
  contents; only the MCP filesystem server exposes `read_file`. The agent adds
  `filesystem` to the plan for `enterprise_documents` questions that contain phrases
  such as "file" or "upload".
- **Tool results are not re-validated for consistency.** SQL and graph outputs are
  formatted into the prompt as supplementary sections; the model can still ignore them
  or mix them with retrieved documents. Evaluation measures tool choice and answer
  facts, but there is no deterministic tool-result verifier.

**Next:** scoped conversation memory with explicit retention controls; a planner that
can ask clarifying questions; tool-result validation.

## Security boundaries

The project implements the core access-control pattern — authenticate, authorize, then
filter before the LLM — and the document path does this genuinely at the Qdrant query
layer. The boundaries that are best-effort are listed here so they are not mistaken
for guarantees.

- **SQL guard is a lexical tokenizer + allowlist, not a full parser.** `validate_sql`
  tokenizes the statement and requires a single `SELECT` (CTEs/`WITH` are rejected).
  Table references must be in the allowlisted business tables — `departments`,
  `employees`, `projects`, `revenue`, `leave_balances` — in schema `public`;
  application/auth tables including `users`, `documents`, `conversations`, `messages`,
  `evaluation_runs`, `retrieval_traces`, `revoked_tokens`, `information_schema`, and
  `pg_catalog` are denied. It rejects comments, multiple statements, backslash escapes,
  dollar-quoted strings, `INTO`, DML/DDL/locking/transaction keywords, and dangerous
  functions and identifier prefixes (`pg_*`, `lo_*`, `dblink*`, `*advisory*`, `*to_xml*`,
  and an explicit function denylist). `LIMIT` is appended when absent and replaced with
  200 when larger than 200 or `ALL`; `OFFSET` must be an integer literal and results are
  fetched with a 200-row cap. `discover_schema` is restricted to the same allowlist.
  This is a lexical guard and can still be wrong in either direction: it may reject
  valid SQL (for example CTEs) and is not proved to catch every construct a full parser
  would. It does not restrict *rows* inside the business tables and is not a substitute
  for a read-only database role. The query runs as the application database user, with
  no `statement_timeout`; a long-running query can occupy a worker. Raw SQL through the
  REST API is Administrator-only, but natural-language SQL is available to any
  authenticated user.
- **Natural-language GraphRAG uses ACL-scoped templates; raw Cypher is the regex-guarded
  Administrator path.** `GraphRAGTool.search()` asks the LLM only for a validated
  single-hop plan (allowed relationship type(s), named entity, direction); the backend
  builds a fixed parameterised Cypher template that always applies
  `$role IN r.allowed_roles AND r.security_rank <= $max_rank` and `LIMIT 25`. Edges
  lacking ACL properties fail closed. `GraphRAGTool.execute()` is Administrator-only
  in REST and MCP; `validate_cypher()` remains regex-based for that path (no enforced
  LIMIT, best-effort write blocking). The Neo4j driver uses application credentials;
  use a read-only Neo4j role for any real deployment.
- **SQL result rows remain unscoped; natural-language GraphRAG is role-scoped with
  limits.** SQL queries can still be asked by any authenticated user about any
  allowlisted business row; there is no row-level or department-level SQL security.
  GraphRAG natural-language lookup applies the caller's role + security ceiling to
  each derived relationship via the template (same `allowed_roles` + `security_rank`
  semantics as Qdrant; `Administrator` must also be listed). It is single-hop only:
  no counts/aggregates or multi-hop traversal; no separate node ACLs (nodes appear only
  through visible edges); legacy/manual edges without ACL properties are hidden; raw
  Cypher is an Administrator break-glass path. Treat business data as shared, synthetic
  data.
- **Raw-query role rules.** REST raw SQL, MCP raw SQL, REST raw Cypher, and MCP raw
  Cypher all require Administrator. Natural-language SQL and authenticated
  natural-language GraphRAG (ACL-scoped) are available to authenticated users;
  `/sql/schema` exposes only the allowlisted business tables.
- **Document labels are uploader-controlled.** Uploaders choose `allowed_roles`,
  `security_level`, and `department`; labels are not validated against an
  authorization policy. The default for `allowed_roles` is the uploader's role plus
  Administrator, which means an admin upload is Administrator-only unless explicit
  roles are passed.
- **Document ACL is a two-part role/security filter, with no metadata bypass.** Qdrant
  requires `allowed_roles` to contain the caller's role **and** `security_rank` to be
  within the role's ceiling. Document list/get endpoints now mirror both conditions in
  `_can_view_document`, so titles/source/roles cannot leak to a role that could not
  retrieve the chunks; an empty `allowed_roles` list matches no role (fail-closed), and
  even Administrator must be listed in `allowed_roles` to see a document through
  retrieval or metadata. All seeded documents and all uploads include
  `Administrator`. The general helper `is_chunk_authorized` still contains an
  Administrator bypass for non-Qdrant callers; the retrieval filter and document
  endpoints do not rely on it.
- **The filesystem path check now uses `Path.is_relative_to`.** `_resolve` resolves the
  candidate and requires it to be relative to the upload root, rejecting `..` traversal
  and sibling-prefix paths such as `uploads-private/`. The upload root is still shared
  with no per-user ownership: any authenticated user using the filesystem tool (or MCP
  filesystem server) can list the common upload directory. Do not use `UPLOAD_DIR` for
  sensitive files.
- **MCP has no real authentication.** The caller asserts `user_email`; the server looks
  up the user and otherwise falls back to a least-privilege Employee profile. Any local
  process able to start or talk to an MCP server can claim any existing user's email.
  The stdio transport is a trusted-local-integration model. Do not expose these
  servers to untrusted clients.
- **MCP fallback is least privilege, not denial.** Missing/unknown identities receive
  an Employee profile rather than an error. That limits document access but is not an
  authentication failure; do not rely on it as a gate.
- **Session rotation is implemented; session administration is not.** Refresh tokens
  rotate on use: the old refresh `jti` is consumed in the same transaction as the new
  pair and a replay is rejected. Logout revokes the presented access token and, when
  supplied, the refresh token; the Next.js logout route sends both. There is still no
  session listing or "revoke all sessions", and password reset does not revoke existing
  access/refresh tokens. Access tokens are short-lived (default 60 minutes).
- **`SECRET_KEY` is enforced only outside development.** In `APP_ENV=development`
  (the default) the app boots with an empty signing secret, but issuing or verifying
  a token then raises; in any other environment boot fails. Always set
  `SECRET_KEY`; never run with the example values.
- **No rate limiting, no account lockout, no bot protection, no MFA, no SSO.** Password
  hashing is bcrypt. There is no password-strength policy beyond what the seed/schema
  implies.
- **No prompt-injection defences or output moderation.** Uploaded documents and tool
  results are untrusted text passed to the model. There is no content scanner, no PII
  redaction, and no instruction/data separation beyond the prompt template. Do not
  ingest untrusted content.
- **`/api/v1/metrics` is unauthenticated.** The verify router is genuinely not mounted
  outside `development`/`staging`/`test` (any other value, including `production` and
  unknown values, yields an empty router and 404s); when mounted it requires
  Administrator. Metrics and health endpoints are open.
- **CORS defaults to localhost origins** (`http://localhost:3000`,
  `http://127.0.0.1:3000`). Change `CORS_ORIGINS` for any other host.
- **Compose still uses development credentials and a local-only posture.** Published
  ports are bound to `127.0.0.1`; PostgreSQL uses `scram-sha-256` password
  authentication (default `eap`/`eap` in dev) rather than `trust`; images are pinned;
  Grafana still falls back to its default admin credentials when `GRAFANA_PASSWORD` is
  unset. There is no TLS/reverse proxy, secrets manager, or resource limiting. Change
  the defaults for any shared host.

**Next:** read-only database roles for SQL and Cypher, real MCP authentication, a
policy layer for document labels, per-user upload ownership, a SQL `statement_timeout`,
password-reset token revocation, rate limiting/lockout, and a security review before
any shared deployment.

## Evaluation

- **The benchmark is small, self-authored, and single-domain.** 57 questions (49
  answerable, 8 unanswerable) over 8 synthetic documents, written by the project
  author. It is useful for comparing configurations and catching regressions, not for
  making general claims about model or retrieval quality. Eight documents is a
  vocabulary, not a corpus. An additional separate `expanded-v1` suite (24 docs,
  43 chunks, 129 questions) is larger but still author-authored/synthetic; it has two
  live passes in its report, no independent human annotation or held-out split, and
  document Recall@8 remains saturated at 1.000. A distractor-hardened v2 (52 docs /
  68 chunks / 165 questions; retrieval-only) lowers default hybrid+rerank Recall@8
  to 0.9866, but it has no completed answer pass and remains author-authored. These
  are additional artifacts, not a general benchmark.
- **The retrieval baseline is one historical provider/model stack.** The committed
  baseline records hybrid retrieval with the reranker enabled and query enhancement
  disabled, BGE embedding/reranker models, and a generation endpoint/model that predates
  the provider-neutral config refactor. A different model, endpoint, chunking setting,
  or strategy changes the config fingerprint and therefore must not be compared to this
  baseline as if it were the same configuration.
- **The live gate is manual.** CI replays the recorded `baseline.json` and runs
  deterministic metric tests; it does not call an LLM, does not touch Qdrant, and does
  not measure live retrieval quality. A live run needs the full stack, the seeded
  corpus, and a configured LLM provider (`LLM_BASE_URL`, `LLM_API_KEY`, `LLM_MODEL`).
  There is no scheduled or pre-merge live benchmark.
- **Live runs are noisy and cost tokens.** Answer/tool metrics move by up to roughly
  0.05 between identical runs; the gate recommends `--repeats N` and the committed
  baseline is a two-run average. A full run is ~58k tokens over ~114 calls on the
  pinned reference stack. Token counts are provider-independent: compare them with your
  own provider's rates and limits and choose a repeat count within your budget.
- **The committed baseline is specific to its recording stack.** It was re-recorded on
  2026-12-17 with `--repeats 2` after the unit-bearing fact-boundary, context-alignment,
  optional-judge, and provider-neutral config changes. Its config snapshot records the
  generation model, endpoint, dataset hash, and config fingerprint, so a run on a
  different endpoint, model, dataset, or retrieval configuration is expected to be
  refused as a mismatch. Re-record it on your configured stack before using live
  comparisons as a quality gate. The deterministic CI replay still verifies the gate
  wiring against the committed payload.
- **Most answer metrics are deterministic lexical checks, not semantic judgments.**
  `answer_correctness` is required-fact coverage; `claim_faithfulness`, `groundedness`,
  and citation metrics are string/overlap checks now scored against the exact sources
  the model saw (the evaluation aligns citations and claims to the selected/renumbered
  context). They can be gamed by parroting facts and can miss paraphrases. The optional
  LLM judge is off by default, is recorded alongside deterministic scores, and never
  replaces them or feeds the merge gate.
- **Per-question details are stored, but no statistical significance testing is
  performed.** Treat small differences as noise; the gate encodes per-metric
  tolerances rather than confidence intervals.
- **Evaluation endpoints require Administrator or Engineering.** Any other role sees
  403 on `/api/v1/evaluation/*`.

**Next:** a larger, independently authored dataset; multi-stack baselines with clear
fingerprints; a scheduled or manually dispatched live run against a known-good
environment; judge calibration against human labels.

## Observability

- **Partial, not a full telemetry stack; no trace backend.** Manual spans go to the
  OTel collector's `debug` exporter; there is no trace UI, span storage, or trace
  search. HTTP spans exist only if `opentelemetry-instrumentation-fastapi` is
  installed, which the pinned requirements do not include; manual spans cover
  retrieval and prompt build.
- **Metrics cover only the backend and Qdrant.** Prometheus scrapes the backend's
  `/api/v1/metrics` and Qdrant; the embedding and reranker FastAPI services expose
  `/health`, `/embed`, and `/rerank` only — no `/metrics`. PostgreSQL and Neo4j scrape
  targets were removed because no exporter/listener is included; add sidecars before
  re-adding them.
- **The Grafana stack is provisioned but minimal.** The dashboard provider path now
  points at the mounted provisioning tree (`/etc/grafana/provisioning/dashboards`), the
  datasource uses the stable `prometheus` UID referenced by the panels, and the invalid
  log panel was replaced with a metrics-backed panel. There are still no alerting
  rules, SLOs, error-budget, or cost dashboards.
- **Logs are stdout plus a volatile buffer.** A `LogTap` is attached to the backend
  logger, so application log records (as well as request access lines) reach the admin
  ring buffer (max 500 entries, last 200 returned). Entries are lost on restart; there
  is no queryable/central log store or correlation search.
- **No alerting or SLOs.** Prometheus rules and Grafana alerting are not configured.
- **Admin status can report "degraded" while the API still serves.** Dependency
  failures at startup are logged, not fatal; `/api/v1/ready` and `/api/v1/admin/status`
  are the places to check.

**Next:** add instrumentation dependencies, exporters for model services and
PostgreSQL/Neo4j, a trace backend, and retention/alerting policy.

## Operations, persistence, and deployment

- **Docker Compose is a local-development topology.** Single host; published ports are
  bound to `127.0.0.1`; no TLS termination, no reverse proxy, no secrets manager, no
  resource limits, no autoscaling, no rolling updates. The backend runs a single
  uvicorn process. Images are pinned and services are health-gated.
- **No database migrations.** Schema is created with SQLAlchemy `create_all` plus
  idempotent business-table DDL at startup. There is no Alembic history, rollback, or
  versioned schema upgrade path; changing a model may require a fresh volume.
- **PostgreSQL is the system of record for business data; other stores are not backed
  up by the app.** Named volumes persist PostgreSQL, Qdrant, Neo4j, model caches, and
  Prometheus/Grafana data, but backup/restore is a manual exercise.
- **No data-retention or deletion workflow for conversations/evaluation runs.** Chat
  history can be deleted per conversation by its owner; there is no cascade for user
  deletion (there is no delete-user endpoint), no retention policy for traces or
  evaluation records.
- **First boot is heavy.** BGE model weights are downloaded into named volumes on first
  start; startup time and memory depend on the host. Compose waits for the
  embedding/reranker healthchecks before starting the backend (healthchecks have a
  60-second start period and 60 retries); the initial model download can take several
  minutes on a cold cache. When running the backend outside Compose, start the model
  services first.
- **The embedding-dimension check at startup is advisory.** A mismatch raises inside
  the container startup, but the FastAPI lifespan catches and logs the error and keeps
  serving; `/ready` does not check the embedding dimension. A model swap that changes
  the dimension should be treated as a deployment error even though the process may
  stay up.
- **Frontend deployment is a production `next start` image built from the same source;
  `NEXT_PUBLIC_API_BASE_URL` is passed as a build arg (it is inlined into the client
  bundle at build time), `SERVER_API_BASE_URL` at runtime.** There is no CDN, image
  optimisation service configuration, or observability for client errors.
- **No Kubernetes/Helm manifests.** This is a stated non-goal for now, not an
  oversight.

**Next:** Alembic migrations, a reverse proxy with TLS, a secrets manager, resource
limits, readiness that includes the model services, and a deployment target beyond
Compose.

## Frontend and testing

- **No frontend unit, component, or end-to-end tests.** CI runs `tsc --noEmit`,
  `next lint`, and `next build`; behaviour is verified manually. There is no
  Playwright/Cypress suite and no accessibility audit.
- **The frontend is a single-operator demo UI.** It has no i18n, no error-boundary
  policy beyond what Next provides, no optimistic stream recovery on reload, and no
  offline/poor-network behaviour. The merged frontend fixes are covered by type-check,
  lint, and build only, not by browser tests: admin create/edit/reset submit a single
  JSON body and surface errors inside the modal; login validates `next` against
  open-redirect targets; middleware keeps the route open while a refresh cookie exists;
  streaming chat refreshes and replays once on 401 and supports Stop/cancel; sources
  are reachable in a mobile overlay. Answers and citations are stored server-side; the
  cited/retrieved source split is derived in the browser from `[Source N]` markers, so
  changing citation formatting requires a matching frontend change.
- **Backend integration/e2e tests use fakes and a SQLite/in-memory path.** They cover
  routing, API, ingestion, retrieval, evaluation, reindex, seed, security-hardening,
  and evaluation-alignment flows without Docker. Only the five `live` tests touch real
  infrastructure, and they are deselected by default.
- **The test count is a moving number.** At this commit pytest collects **398 non-live
  tests (338 unit + 60 integration/e2e)** and **5 live tests**. If tests change, update the
  README, this page, and the profile blurb together.
- **No load, chaos, or long-running soak tests.** Performance numbers from the
  evaluation baseline are single-run means on one machine, not throughput or scaling
  claims.

**Next:** a Playwright smoke suite for login → upload → chat → evaluation, component
tests for the chat source split, accessibility checks, and a CI job for the frontend
tests.

## Provider and configuration notes

- **Only the chat endpoint is provider-portable.** `LLM_BASE_URL`, `LLM_API_KEY`, and
  `LLM_MODEL` target any OpenAI-compatible `/chat/completions` endpoint through
  `OpenAICompatibleLLM`; all three are required and have no defaults. The embedding and
  reranker services are BGE-specific FastAPI wrappers with their own environment
  variables; swapping them is a model-serving change, not a URL change. The optional
  evaluation judge shares the configured endpoint and key and can use a different model
  id via `EVAL_JUDGE_MODEL` (defaults to `LLM_MODEL`).
- **Rate-limit handling is generic and there is no quota assumption.** The client retries
  transient HTTP 429 responses (up to four times) using `Retry-After`,
  `x-ratelimit-reset-tokens`, or a bounded backoff, and fails fast with an `LLMError`
  when a response advertises an exhausted daily cap. Providers differ in how they
  report limits and pricing; no vendor-specific throttling policy, tier, or token quota
  is assumed. Monitor your own usage via the token counters and configure retries/budget
  for your provider.
- **Config lives in environment variables and is read at startup.** Some settings are
  cached via `lru_cache`; changing `.env` requires a backend restart. There is no
  hot-reload of retrieval settings or admin UI for configuration.
- **`.env.example` contains settings not read by the app** (for example
  `ENABLE_PARENT_CHILD`), and some values are development defaults. Treat the
  application config (`backend/app/config.py`) as the authoritative list.
- **The API is versioned under `/api/v1` but carries no formal compatibility
  guarantee.** It is a portfolio artifact; expect interfaces to evolve with the
  specs.

## What is implemented vs. what comes next

| Area | Implemented now | Not yet / next |
|------|-----------------|----------------|
| Ingestion | PDF/DOCX/MD/TXT parsing, validation, checksums, chunking, embed + Qdrant upsert via API, delete; in-place staged reindex; idempotent seeding that indexes the 8-document demo corpus (no graph seed); opt-in document-driven graph extraction with chunk/evidence provenance, transactional replace, and delete cleanup | Dedupe/retention policy; automated recovery for a post-swap reindex failure; background extraction jobs; migrations |
| Retrieval | Vector + hybrid (BM25 + RRF), optional rerank, optional enhancement, metadata filters, traces | Meaningful parent–child expansion, standalone lexical strategy, embedding-model migration tooling |
| Agent | LangGraph classify → plan → tools → aggregate; streaming path; fixed category plans; calculator | Conversation memory, dynamic planning, clarifying questions, web search, multi-agent coordination |
| Structured / graph | Natural-language SQL guarded by a tokenizer + business-table allowlist and a 200-row `LIMIT` clamp (raw SQL Administrator-only); natural-language GraphRAG is ACL-scoped through validated single-hop templates (LLM plans; backend builds Cypher; raw Cypher Administrator-only); seeded business tables; opt-in document-derived entities/edges with provenance/ACL (Neo4j starts empty) | Full SQL parser or database-enforced read-only role, `statement_timeout`, read-only Neo4j role, row-level security, role-scoped results, entity resolution and graph citations |
| Evaluation | 57-question dataset, deterministic metrics with context alignment and unit-aware fact matching, persisted runs, baseline gate, deterministic CI replay, fixed optional judge with optional model override, baseline re-recorded on the configured stack | Larger independent dataset, scheduled live runs, judge calibration, baseline sweeps across model stacks |
| Observability | JSON logs + LogTap admin buffer, Prometheus endpoint scraping backend + Qdrant, provisioned Grafana datasource/dashboard, OTLP collector with manual spans and admin log/status views | Trace backend/UI, auto-instrumentation packages, model-service metrics, alerting, retention |
| UI | Next.js pages: login, chat with streaming/citations/history, 401 refresh/replay, Stop/cancel, mobile sources overlay; documents; evaluation; admin users/collections/logs with fixed CRUD and visible errors | Frontend test suite, accessibility audit, error/empty-state hardening beyond the fixed flows |
| Security | JWT + rotating refresh tokens, revocation of both tokens on logout, RBAC, Qdrant ACL mirrored by document metadata endpoints (fail-closed empty roles), tokenizer/allowlist SQL guard, `is_relative_to` filesystem sandbox, verify router unmounted outside non-prod envs | MCP auth, tenant isolation, password-reset token revocation, rate limiting/lockout, policy-enforced document labels, prompt-injection defences |
| Ops | 10-container Compose stack with healthchecks, localhost-bound ports, `scram-sha-256` Postgres, pinned images, `.dockerignore` files, named volumes, corrected dev helper scripts | Kubernetes/Helm, migrations, backup automation, TLS/reverse proxy, scaling |

## Maintaining this page

This page is intentionally easy to trim. When a parallel fix lands, update the
corresponding item here **and** the places that repeat the claim:

- Seed behavior/indexing: Quickstart step 4 in [`README.md`](../README.md), this page's
  [Seeding and demo data](#seeding-and-demo-data), and the "CI vs. live" note in
  [`docs/evaluation/README.md`](./evaluation/README.md).
- Test counts: the "Status at a glance" table and Testing section of
  [`README.md`](../README.md) and this page.
- Parent–child: README "What is implemented", `docs/architecture/diagrams/parent-child-retrieval.mmd`,
  and `docs/development/implementation-notes.md`.
- MCP identity: README Security/MCP sections, `docs/security/README.md`, and
  `docs/architecture/diagrams/mcp-architecture.mmd`.
- Observability: README Observability, `docs/security/README.md` if relevant, and
  the observability diagrams under `docs/architecture/diagrams/`.
- SQL / seed / reindex / token rotation / compose hardening: README Quickstart,
  Security model and Testing; `docs/api/README.md`; `docs/security/README.md`;
  `docs/deployment/README.md`; `docs/development/implementation-notes.md`; and the
  SQL, lifecycle, auth and deployment diagrams.
- Baseline provenance: README Evaluation, `docs/evaluation/README.md`, and the
  evaluation diagram.
- Provider/model configuration: README Environment variables and Testing,
  `docs/deployment/README.md`, `docs/development/implementation-notes.md`,
  `docs/evaluation/README.md`, specs, and the LLM/env diagrams.

If you change code in a way that alters a claim here, change the docs in the same
commit. The README is a description of the code at HEAD, not an aspiration.
