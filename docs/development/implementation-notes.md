# Implementation Notes & Documented Deviations

This file records where the implementation makes a deliberate choice that a
reader of the SRS might not expect. The specs remain the source of truth for
*requirements*; this page explains *how* each requirement was realized and any
intentional deviations.

---

## The LLM endpoint is fully configuration-driven

`OpenAICompatibleLLM` (`app/tools/llm.py`) calls any OpenAI-compatible
`/chat/completions` endpoint. `LLM_BASE_URL`, `LLM_API_KEY`, and `LLM_MODEL` are all
required for LLM-backed features and have **no defaults** — no vendor, URL, or model is
built in. The app can boot with them unset, but an attempted call raises an `LLMError`
naming the missing variables:

```dotenv
LLM_BASE_URL=https://your-provider.example/v1
LLM_API_KEY=<your-api-key>
LLM_MODEL=<your-model-id>
```

The client appends `/chat/completions` to `LLM_BASE_URL`, sends a Bearer
`LLM_API_KEY`, and puts `LLM_MODEL` in the request. Regular completions and streaming
use the same endpoint; the stream parser tolerates usage-only gateway frames
(`choices: []`) at the end of a stream.

**Rate limits** are handled generically. On HTTP 429 the client retries (up to four
times) after the delay named by `Retry-After` or `x-ratelimit-reset-tokens`, or a
bounded default backoff. A 429 whose body advertises a daily cap fails fast with an
`LLMError` rather than sleeping until reset. No quota, pricing, tier, or rate-limit
plan is assumed — whatever contract you have with your provider is yours to configure
and monitor.

**Evaluation config snapshots** always record `generation_model` and
`generation_base_url`, so switching endpoint or model changes the config fingerprint
and cannot silently compare against an older baseline. The optional LLM judge is off
by default (`EVAL_JUDGE_ENABLED=false`); when enabled it uses the same endpoint and
key, with an optional `EVAL_JUDGE_MODEL` override that defaults to `LLM_MODEL`. Its
score is recorded alongside deterministic metrics and never replaces them.

---

## Query enhancement is disabled by default (FR-015)

FR-015 requires the pipeline to *support* four enhancement techniques (Query
Rewriting, Query Expansion, Multi-Query Retrieval, HyDE), each independently
toggleable via configuration.

**Implementation**: all four ship implemented (`app/rag/query_enhancement.py`)
but default to **off** in `app/config.py`:

```python
query_rewrite_enabled: bool = False
query_expansion_enabled: bool = False
multi_query_enabled: bool = False
hyde_enabled: bool = False
```

Rationale: each enabled stage adds at least one LLM round-trip per query.
Out of the box the platform prioritizes latency and zero-cost retrieval;
enable stages via `.env` when quality matters more than p50 latency. When
enabled, every stage degrades gracefully to the original query on failure,
and the full enhancement breakdown is captured in each request's
retrieval trace (visible at `/api/v1/retrieval/explain/{request_id}`).

This satisfies the acceptance criterion ("can be enabled or disabled
independently", "configuration-driven") — "support" does not imply "on".

## relationship_query plans two tools, not one (FR-028)

FR-028 says the agent shall minimize unnecessary tool calls ("only the
minimum required tools should be executed").

**Implementation**: `relationship_query → ["graphrag", "enterprise_rag"]`.

Rationale: GraphRAG answers *who relates to whom* from the knowledge graph,
but graph coverage is only as good as the seeded/ingested entities. If the
graph returns nothing (entity never ingested), falling back to enterprise RAG
lets the agent still answer from documents that mention the relationship —
instead of returning an empty answer. This is a deliberate quality-over-
minimum-tools trade-off for this one classification; all other categories
plan exactly their single source of truth (`structured_data → [sql]`,
`calculation → [calculator]`, `enterprise_documents → [enterprise_rag]`).
The unit test `test_plan_routes_relationship_question_to_graphrag` pins this
behavior.

## Live-infrastructure tests are skipped by default (FR-050)

FR-050 requires integration tests against real infrastructure. These live in
`tests/integration/test_live_infra.py` marked `@pytest.mark.live` and require
`docker compose up` with all healthchecks passing.

Default runs exclude them (`pytest.ini`: `addopts = -q -m "not live"`) so
`pytest` works on any machine without Docker. Run them explicitly with:

```bash
pytest -m live        # after docker compose up -d
```

## Non-streaming answers use complete(), streaming bypasses the graph

The LangGraph graph ends at an `aggregate` node that calls `complete()` once
and stores the final string. Streaming (`POST /chat/stream`) does **not** run
the full graph: it uses `run_pipeline()` (classify → plan → tools), builds the
prompt, then opens the LLM stream directly. This keeps async generators out of
LangGraph state (serializing a generator breaks it) and means the two chat
endpoints share the exact same tool pipeline — only answer delivery differs.

## Embedding dimension is checked at startup (but does not abort the process)

On boot the backend queries the embedding service's `/health`, which reports the true
dimension of the loaded model, and compares it with `EMBEDDING_DIMENSION`. Rationale:
a model swap that changes dimensionality would otherwise embed new documents into a
Qdrant collection built for another space — retrieval quality collapses silently.

What actually happens on mismatch: `Container.startup()` raises `RuntimeError`, but the
FastAPI lifespan catches startup-dependency errors, logs them, and keeps serving.
Readiness endpoints report datastore state, not the embedding dimension. So the check
surfaces a problem in the logs but is **not** a fail-fast guard at this commit. Treat a
mismatch as a deployment error: rebuild the Qdrant collection and reindex. If the
embedding service is unreachable when the backend starts, the check is skipped
(`reported = None`). See [Limitations](../limitations.md#operations-persistence-and-deployment).

## Demo seed passwords and what seeding covers

Seed accounts use `SEED_DEFAULT_PASSWORD` + `-<role-lowercase>` suffixes (for example
`...-administrator`). `SEED_DEFAULT_PASSWORD` is required when `APP_ENV` is not
`development`; in development, an unset value generates a random one-time password for
newly created accounts and prints it in the seed log. There is no repository placeholder
fallback. Existing demo users are **never** modified by a seed re-run: changing the
variable only affects accounts created afterwards, so rotate through the admin
reset-password endpoint or recreate the account/volume.

Seeding covers missing users, missing business rows (`ON CONFLICT DO NOTHING`) and the
eight sample documents. It does not seed Neo4j; the graph starts empty and is populated
only by opt-in document extraction. When the embedding service and Qdrant are reachable,
the seeder chunks,
embeds, and indexes the samples with stable `seed-*` IDs; a document is skipped only
when its checksum/status are current and Qdrant actually holds points for it, so a
fresh Qdrant volume or missing vectors are re-indexed on the next run. If either vector
dependency is unavailable the seeder prints a skip message and leaves the documents
pending; the backend still boots. Compose waits for the model services to be healthy
before starting the backend, so the normal startup path indexes the corpus. See
[Limitations § Seeding and demo data](../limitations.md#seeding-and-demo-data) and the
README Quickstart.

## Reindex updates the existing row in place

`POST /api/v1/documents/{id}/reindex` replays the stored original bytes under
`UPLOAD_DIR` into the same `Document` row. `IngestionService._replace_existing` embeds
the new chunks under a staging document ID while the old vectors stay live, deletes the
old generation, re-keys the staged points to the real ID (one retry), and only then
commits the row with a bumped minor version. Failures before the swap keep the old
vectors and the old row; a failure after the old vectors are removed keeps the staged
generation under its staging ID for recovery and is logged. Seeded documents are
indexed from `SAMPLE_DOCUMENTS` and have no stored original file, so reindex on
`seed-*` rows returns "Original file is not stored" — re-run the seeder instead.

## SQL guard: tokenizer + allowlist, not a regex

`validate_sql` now tokenizes the statement (quote-aware) and enforces: a single
`SELECT` (CTEs/`WITH` rejected), allowlisted business tables in `public`
(`departments`, `employees`, `projects`, `revenue`, `leave_balances`), no app/auth
tables or system catalogs, no comments/multiple statements/backslash escapes/dollar
quotes, no `INTO`/DML/DDL/locking/transaction keywords, and no dangerous functions or
identifier prefixes. `LIMIT` is appended when absent and clamped to 200 (`ALL` and
larger values are replaced); `OFFSET` must be an integer literal. `discover_schema`
uses the same allowlist. The raw-SQL REST route is Administrator-only. This is a
lexical guard, not a full parser or read-only database role — there is no
`statement_timeout`, and rows inside the business tables are not role-scoped. See
[Limitations § Security boundaries](../limitations.md#security-boundaries).

## Refresh tokens rotate; logout revokes both tokens

`/auth/refresh` checks the refresh `jti` against `revoked_tokens`, issues a new pair,
and records the old refresh `jti` in the same transaction, so replay (or a concurrent
reuse) is rejected. `/auth/logout` accepts an optional `refresh_token` body alongside
the Bearer access token, revokes both presented `jti`s, and requires at least one valid
token; the Next.js logout route sends both cookies and clears them. Password reset still
does not revoke existing tokens, and there is no rate limiting/lockout or session
listing. The verify router is genuinely empty outside `development`/`staging`/`test`
(default-deny, case-insensitive), and the document list/get endpoints mirror the Qdrant
`allowed_roles` + `security_rank` ACL with empty roles failing closed. The filesystem
guard now uses `Path.resolve` + `Path.is_relative_to`. See
[Security](../security/README.md).

## The evaluation baseline was re-recorded on the configured stack

The committed `baseline.json` was re-recorded on 2026-12-17 with `--repeats 2` on the
configured stack, after the evaluation-integrity and provider-neutral config changes:
unit-bearing facts now use digit boundaries (`5 days` no longer matches `25 days`),
claims/citations are scored against the exact selected/renumbered sources the model
saw rather than raw retrieval, optional-judge tuple handling was fixed, and the
config snapshot records `generation_base_url`/`generation_model` and judge defaults.
The baseline's dataset hash, config fingerprint, and recorded metrics all belong to
that stack. A live run on another endpoint, model, dataset, or retrieval
configuration is expected to be refused as an incompatibility until the baseline is
re-recorded there; CI only replays the recorded payload. See
[Evaluation](../evaluation/README.md).

## Compose and observability wiring were hardened

Compose now binds all published ports to `127.0.0.1`, uses `scram-sha-256` (password
auth) for PostgreSQL, pins images, waits for embedding/reranker health before the
backend (and for the backend's `/api/v1/ready` body before the frontend), passes
`NEXT_PUBLIC_API_BASE_URL` as a frontend build arg, adds `.dockerignore` files, points
the backend's OTLP endpoint at the collector, and attaches `LogTap` to the backend
logger. Prometheus scrapes only the backend and Qdrant; the Grafana provider path and
datasource UID are fixed so the dashboard is provisioned, and the invalid log panel was
replaced. OTel auto-instrumentation packages remain uninstalled: only manual spans are
recorded and the collector still uses the `debug` exporter with no trace UI. See
[Observability](../../README.md#observability) and
[Limitations § Observability](../limitations.md#observability).

## Frontend session and chat hardening

Admin create/edit/reset now send a single JSON body and surface errors inside the
modals. Login validates the `next` target to prevent open redirects. Middleware keeps a
route open while a refresh cookie exists; API/streaming requests refresh once and
replay on 401, and the logout route clears both tokens. Streamed chat supports
Stop/cancel (aborting the request and resetting streaming state on New chat, switch, or
unmount) and exposes Sources in a mobile overlay. These flows are covered by
type-check, lint, and production build only — there is still no frontend test suite.

## The chat surface is one framed workspace, not three cards

`frontend/app/(app)/chat/page.tsx` renders the chat as a single frame — tinted
history pane on the left, white thread in the middle, tinted sources pane on the
right — with flat panes divided by hairline borders. It is deliberately *not*
three separate cards: chat is a reading surface, and only the user's turn is a
distinct object.

Consequences a reader should not be surprised by:

- **Answers carry no bubble and no shadow.** Model output renders as Markdown
  (GFM tables, lists, code, inline emphasis) directly on the canvas, and citation
  markers become superscript chips. Tables and code need the full column width,
  so the assistant side is never width-constrained; only user prompts are capped
  (85%) and styled as soft bubbles.
- **Both side panels are collapsible and each owns its toggle.** The chevron sits
  in the pane's own header (`PanelToggle` in the page module) and points the way
  the pane will move — left-pane chevron points left when open, right-pane
  chevron points right. The matching *expand* chevron is rendered in the thread
  header only while that pane is hidden, so there are never two controls for the
  same panel on screen.
- **Panels are hidden below `lg`.** The thread and composer work at 390 px
  without horizontal overflow; history and sources are desktop-only affordances,
  and a "New chat" button appears in the thread header at those sizes.
- Layout values come from `frontend/DESIGN.md` (canvas, hairline, radius and
  shadow levels). The one hard-coded value is the `#171717` empty-state mark,
  matching the wordmark in `AppShell`.

## The chat UI derives "cited" sources from the answer text

The sources panel does not list everything retrieval returned. It splits them:
**Cited** are the documents the answer's own markers point at; **Retrieved** are
the rest of the retrieval set. Both are deduplicated per document, keeping that
document's highest-scoring chunk, and both are labelled by document title.

That split is computed in the browser, not returned by the API:

```ts
const CITATION_MARKER = /[\[【][\s\u00a0\u202f]*source[\s\u00a0\u202f]*(\d+)[\s\u00a0\u202f]*[\]】]/gi;
```

The generator emits `[Source N]` and `【Source N】` (fullwidth, with optional
inner whitespace, including narrow no-break space), so the frontend parses the
same marker forms the backend's `_CITATION_RE` accepts.
`POST /api/v1/chat/stream` is unchanged and no extra field was added, which also
means answers stored before this change still render. The trade-off is
duplication: **changing the citation format means changing
`frontend/app/(app)/chat/page.tsx` in the same commit as the prompt or
`app/evaluation/metrics.py`**, or the chips and the cited/retrieved split go
empty while the backend still scores citations correctly.
