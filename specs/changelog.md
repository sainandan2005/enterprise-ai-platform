# Changelog

## 1.2.2 — 2026-12-25

Graph ACLs and template-scoped GraphRAG lookup.

- Natural-language GraphRAG no longer executes LLM-written Cypher. The LLM plans a
  validated single-hop lookup (allowed relationship types, named entity, direction);
  the backend runs a fixed parameterised Cypher template that always applies
  `$role IN r.allowed_roles AND r.security_rank <= $max_rank` and `LIMIT 25`.
- Derived Neo4j relationships now carry `allowed_roles` and `security_rank` copied
  from the source document (same semantics as Qdrant). Edges lacking ACL properties
  fail closed for natural-language lookup; reindex to populate legacy edges.
- Raw Cypher (`GraphRAGTool.execute`) now requires Administrator in both REST and the
  MCP graph server; REST retains the 403 guard. The raw-Cypher regex guard remains.
- Live ACL verification on the demo corpus (allowed roles Administrator+Engineering):
  “Who reports to Maya Rao?” returned 3 rows for Administrator/Engineering and 0 for
  HR/Employee; raw Cypher returned 403 for Engineering/HR. Demo docs and graph were
  cleaned up afterward.
- Docs/security/architecture/diagrams updated. Tests: 387 non-live (328 unit + 59
  integration/e2e) + 5 live. Known residuals: single-hop templates only (no
  aggregates/multi-hop), no node ACLs, MCP identity caller-asserted, SQL rows unscoped.

## 1.2.1 — 2026-12-25

Remove the hardcoded demo graph seed; the Neo4j graph is now document-only.

- Deleted `SEED_CYPHER` and `GraphClient.seed()`; `python -m app.seed` no longer touches
  Neo4j. The graph starts empty and is populated only by upload/reindex extraction with
  `GRAPH_EXTRACTION_ENABLED=true` (or the opt-in `scripts/seed_graph_demo.py` demo corpus).
- Demo extraction/QA rerun against an empty graph: 12 nodes, 27 edges, all 27 with
  provenance and 0 without; GraphRAG QA 6/6; extraction P/R/F1 1.000 on the curated
  two-document demo corpus. Demo docs and nodes were cleaned up after the run.
- Docs, architecture diagrams, and `docs/graphrag.md` updated to remove all demo-graph-seed
  references. Tests: 377 non-live (320 unit + 57 integration/e2e) + 5 live tests.

## 1.2.0 — 2026-12-24

Document-driven GraphRAG extraction (opt-in; branch `feat/document-graph-rag`).

- **Extraction**: with `GRAPH_EXTRACTION_ENABLED=true`, upload and reindex run one
  LLM call per chunk over a fixed Employee/Department/Project/Technology and
  `REPORTS_TO`/`MANAGES`/`BELONGS_TO`/`WORKS_ON`/`USES`/`DEPENDS_ON` ontology.
  Every relationship requires a verbatim evidence substring; entity types, endpoint
  types, duplicate triples, and unsupported relations are validated in code.
- **Storage and lifecycle**: derived Neo4j edges carry `source_document_id`,
  `source_chunk_id`, `evidence`, `source_document_title`, `source_document_version`,
  `extraction_version`, and `extracted_at`. Reindex replaces a document's edges in
  one transaction; extraction runs before any mutation, so a failed extraction keeps
  the previous graph generation. Document deletion removes its derived edges before
vectors. Graph extraction remains best-effort with respect to ingestion (document stays indexed; reindex retries).
- **Query**: the GraphRAG prompt now asks for provenance columns; without the opt-in
  flag, uploads never write to Neo4j. Full reference: `docs/graphrag.md`.
- **Demo/evaluation**: relationship-rich demo docs and gold labels under
  `backend/app/graph/demo_docs/`, plus `scripts/seed_graph_demo.py`,
  `scripts/eval_graph_demo.py`, and `scripts/eval_graph_qa.py`. Observed run
  (2026-12-24, DeepSeek V4.1 Flash 1214): extraction entities 12/12 and relationships
  22/22 unique triples (P/R/F1 1.000 on the curated demo), GraphRAG QA 6/6. These are
  small self-authored demo results, not a general benchmark or part of the baseline.
- **Tests**: 378 non-live (321 unit + 57 integration/e2e) + 5 live tests.

## 1.1.2 — 2026-12-17

Live evaluation baseline re-record and documentation reconciliation.

- **Baseline**: `backend/tests/evaluation/baseline.json` was re-recorded from two
  live runs on the configured OpenAI-compatible stack (hybrid retrieval, reranker on,
  enhancement off, top-k 8) on the clean 8-document seeded corpus. The new recording
  carries the current metric definitions (unit-bearing fact boundaries, context-aligned
  citation/answer scoring), provider-neutral generation config and endpoint fields, and
  `repeats: 2`. Recorded metrics changed with the stack and fixes;
  `answer_correctness` is 0.9694, `claim_faithfulness` 0.8755, `tool_correctness`
  0.9825, and `recall_at_8` remains 1.0.
- **Docs**: baseline-provenance notes across README, docs, and diagrams now describe
  the committed recording instead of an earlier, pre-fix stack. CI still only runs the
  deterministic tests and the recorded-baseline replay; a live run on another
  endpoint, model, dataset, or retrieval configuration stays refused until the
  baseline is re-recorded there.

## 1.1.1 — 2026-12-16

Provider-neutral and quota-independent LLM refactor. The platform remains a
reference architecture, not a production-hardened product; see `docs/limitations.md`.

- **LLM configuration**: the provider contract is now `LLM_BASE_URL`, `LLM_API_KEY`,
  and `LLM_MODEL`, all required for LLM-backed features with **no defaults**. Any
  OpenAI-compatible `/chat/completions` endpoint works; the client (`OpenAICompatibleLLM`)
  appends `/chat/completions` and sends a Bearer key. Missing settings raise an `LLMError`
  naming the unset variables. Vendor-specific environment names and defaults were removed.
- **Optional judge**: `EVAL_JUDGE_ENABLED` remains off by default; `EVAL_JUDGE_MODEL` is
  optional and defaults to `LLM_MODEL`. The judge shares the configured endpoint and key
  and never replaces deterministic scores. Evaluation config snapshots always record
  `generation_model` and `generation_base_url` (plus the judge model when enabled).
- **Quota independence**: rate-limit handling is generic — HTTP 429 responses are retried
  using `Retry-After` / `x-ratelimit-reset-tokens` or a bounded backoff, and a daily-cap
  response fails fast with an `LLMError`. No provider tier, free-plan allowance, pricing,
  or daily token quota is assumed anywhere in the code or docs. Token counters remain as
  provider-independent cost visibility.
- **Streaming robustness**: OpenAI-compatible gateways may send usage-only frames
  (`choices: []`) at the end of a stream; the parser treats them as no-content frames.
- **Cross-platform baseline identity**: dataset hashing normalizes CRLF/CR line endings
  to LF, so a baseline recorded on Windows and checked on Linux (or vice versa) has the
  same dataset hash. The committed baseline's dataset hash and config fingerprint were
  corrected to the canonical value; its recorded metrics are unchanged.
- **Tests/CI**: new unit tests cover the provider/configuration contract and
  line-ending-independent dataset hashing (307 unit + 56 integration/e2e = 363 non-live;
  5 live tests remain opt-in). CI no longer receives a
  vendor LLM secret; hermetic tests inject dummy `LLM_*` values and use faked providers.
- **Docs/specs**: README, docs, specs, and `.github` docs are vendor-neutral and
  quota-independent. The baseline recorded on an earlier provider/model stack predated
  the metric fixes and provider-neutral config fields; it was re-recorded on the
  configured stack in 1.1.2.

## 1.1.0 — 2026-12-16

Portfolio/reference-architecture hardening pass. The platform is still a
single-workstation reference implementation, not a production-hardened product;
see `docs/limitations.md`.

- **LLM provider**: the chat endpoint became configurable via an OpenAI-compatible base
  URL (superseded by the provider-neutral `LLM_BASE_URL`/`LLM_API_KEY`/`LLM_MODEL`
  contract in 1.1.1). Both completion and streaming paths use the configured endpoint.
- **Evaluation**: unit-bearing numeric facts are digit-bounded (`"5 days"` no longer
  matches `"25 days"`); answer/citation scoring uses the exact selected context
  sources the model saw; the opt-in LLM judge no longer crashes and records
  failures safely; baseline consistency is guarded by a test. The baseline was
  re-recorded after these fixes in 1.1.2.
- **Security**: SQL validation moved from a keyword regex to a tokenizer plus
  business-table allowlist, LIMIT clamp, and side-effect denylist; raw SQL REST is
  Administrator-only. Refresh tokens rotate on use and are revoked on logout.
  Verify routes are not mounted outside dev/staging/test. Filesystem containment
  uses `Path.is_relative_to`. Document metadata list/get mirrors the Qdrant ACL.
- **Demo/ingestion**: `python -m app.seed` indexes the eight sample documents when
  infrastructure is available, merges the Neo4j demo graph without deleting data,
  and never resets existing passwords. `SEED_DEFAULT_PASSWORD` is required outside
  development. Reindex updates the existing document row in place.
- **Frontend**: admin create/edit/reset payloads fixed; modal errors visible;
  session refresh works with the refresh cookie; chat streaming can be cancelled;
  sources are reachable below the `lg` breakpoint.
- **Operations**: Compose ports bound to localhost, Postgres password auth, pinned
  images, health-gated startup, Docker build contexts narrowed, Grafana dashboard
  provisioning and Prometheus scrape targets corrected, OTLP endpoint wired to the
  collector, and the admin log buffer now receives structured application logs.
- **Docs**: README and docs rewritten around the reference-architecture scope,
  with a candid `docs/limitations.md` and a suggested profile update.

## 1.0.0 — 2026-08-03

Initial release of the Enterprise AI Platform.

- **Auth**: JWT login/refresh/logout with 5 roles (Administrator, HR, Finance, Engineering, Employee)
- **Documents**: PDF/DOCX/MD/TXT upload, validation, chunking (recursive token strategy), versioned metadata store, reindex, delete
- **Retrieval**: Hybrid Search (semantic + BM25-style keyword, RRF), per-request pipeline trace (`/retrieval/explain`), role- and security-level metadata filtering enforced before context construction
- **AI tools**: SQL tool (read-only validated text-to-SQL), GraphRAG (read-only Cypher on Neo4j), safe arithmetic calculator
- **Agent**: LangGraph classifier → planner → tool executor → aggregator; minimum-tool routing (source-of-truth first)
- **LLM**: configurable OpenAI-compatible chat completions, streaming chat via SSE
- **MCP servers**: enterprise-rag, sql, graph, filesystem
- **Observability**: structured JSON logs, Prometheus `/metrics`, request tracing hooks, `/admin/status` health matrix
- **Evaluation**: benchmark dataset, Recall@K / Precision@K / MRR / nDCG, historical runs and benchmark comparison
- **Frontend**: Vercel-inspired design system (DESIGN.md), login, chat with citations, documents, admin console, evaluation dashboard
