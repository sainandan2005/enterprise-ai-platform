# Changelog

## 1.4.6 — 2027-01-02

Documentation and Mermaid-diagram maintenance.

- Validation of all 32 `.mmd` files with `@mermaid-js/mermaid-cli@11.4.2` found five
  parse failures: `authn-flow`, `document-lifecycle`, `langgraph-workflow`,
  `overall-system-architecture`, and `request-sequence`. Fixed semicolon/arrow/pipe
  and edge-label quoting issues without changing their meaning; all 32 now compile.
- Reconciled stale architecture claims: Neo4j is document-derived and starts empty
  (not a MERGE-seeded demo org graph), and GraphRAG natural language uses the
  validated ACL-scoped template rather than LLM-written Cypher (raw Cypher remains
  Administrator-only).
- Checked local Markdown relative links across docs/README: 0 broken.
- Architecture README now records the Mermaid CLI version/validation command.

## 1.4.5 — 2026-12-28

Make small-talk routing conservative and generic.

- `general_conversation` is now allowed only for an explicit small-talk allow-list
  (greetings, thanks, identity/capability questions). If the LLM labels any other
  substantive question as general_conversation, it falls through to the heuristic and
  is routed to enterprise_documents unless a real structured/relationship/calculation
  intent is detected.
- Fixed the heuristic's substring "hi" check, which could match "which"/"history".
- Strengthened the classifier prompt ("when unsure, choose enterprise_documents").
- Added two tests; full suite 398 non-live (338 unit + 60 integration/e2e).

## 1.4.4 — 2026-12-28

Resume/profile questions no longer get misclassified as general conversation.

- LLM classification sometimes returned `general_conversation` for a question about a
  named person's internship; the agent then planned no tools and gave a no-context
  refusal. Added a post-classification guard: resume/profile terms (internship,
  resume, education, work history, etc.) force `enterprise_documents`. Strengthened
  the classifier prompt, heuristic fallback, and added two tests (resume question and
  plain greeting).
- Verified HR chat: question now routes to `enterprise_rag`, returns both internships
  (JPMorgan Chase & Co. and Igebra.ai) with 8 resume/other citations.
- Tests: 396 non-live (336 unit + 60 integration/e2e) + 5 live. Backend rebuilt.

## 1.4.3 — 2026-12-28

Fix Administrator-inclusive uploads and document delete/reindex UX.

- Uploads now always include Administrator in `allowed_roles`, even when an explicit
  list omits it. This prevents HR-only documents that only an Administrator can delete
  yet the Administrator cannot see.
- Documents UI shows Reindex/Delete only to Administrators; non-admin users no longer
  see controls that always return 403. Upload hint updated.
- Documents upload controls are hidden for roles without upload permission (Employee),
  matching the upload endpoint's Administrator/HR/Finance/Engineering allow-list.
- Local data repair: the existing HR-only resume document now has roles
  ["HR", "Administrator"] (DB row + Qdrant payload).
- Added regression test; full suite 394 non-live (334 unit + 60 integration/e2e).
  Frontend typecheck/lint pass; backend and frontend containers rebuilt.

## 1.4.2 — 2026-12-28

Role-aware Evaluation navigation and access-denied UX.

- The Evaluation nav item is shown only to Administrator and Engineering roles;
  Administration is shown only to Administrator. Direct navigation by an
  unauthorized role (for example HR) now shows an explicit restriction message
  instead of the misleading "Unable to reach the evaluation API" error.
- The evaluation page handles 403 responses from its two GET endpoints separately
  from network failures; no backend authorization rule changed (evaluation remains
  Administrator/Engineering-only).
- Frontend typecheck and lint pass; frontend container rebuilt.

## 1.4.1 — 2026-12-27

Expanded-v2 answer-generation pass completed cleanly after retrying 18 failures.

- Original v2 answer pass finished with 18/165 generation failures from endpoint rate
  limits. The 18 failed questions were rerun individually (not the whole suite); all
  succeeded. Merged details now have answer_generation_failures=0.
- Clean one-pass metrics: answer correctness 0.7904, claim faithfulness 0.8720,
  groundedness 1.0000, citation precision 0.8534, refusal correctness 1.0000,
  retrieval Recall@8 0.9866, MRR 0.7209. Per-stratum answer correctness: single-fact
  0.8438, multi-hop 0.8526, comparative 0.6957, multi-document 0.7110.
- Both the successful retry run and original failed attempt are retained; the final
  report records 18 retried / 0 still failed. Still one pass, author-authored, no
  independent annotation. A separate retrieval-improvement branch
  (feat/hybrid-stopword-query) is not merged and not part of this result.

## 1.4.0 — 2026-12-26

Expanded-v2 distractor-hardened retrieval suite.

- Added 28 near-duplicate alternate-edition distractor documents (changed
  numbers/dates/roles) to expanded-v1: 52 documents / 68 chunks. Manifest and
  corpus hash in `expanded_v2_corpus_manifest.json`.
- Added `expanded_benchmark_v2.json`: 165 questions (dataset version 4) =
  expanded-v1 129 + 24 hard-subset two-document questions + 12 new three-doc
  questions; 149 answerable, 16 unanswerable. Seed/validate scripts added;
  `eval_expanded.py` accepts dataset/manifest/suite/version/min-documents.
- Retrieval-only ablation (149 answerable, top_n=50): default hybrid+rerank
  Recall@8 0.9866, MRR 0.7086, nDCG 0.7758, chunk recall 0.997; vector+rerank
  0.9888/0.7176; hybrid no-rerank 0.7640; vector no-rerank 0.9644. The default is
  no longer saturated at Recall@8.
- An answer-generation pass was started but abandoned after 8/165 questions in
  44 minutes because the configured endpoint repeatedly rate-limited; v2 is a
  retrieval-only stress test until rerun. Original v1 answer metrics are unchanged.
- Tests: 393 non-live (334 unit + 59 integration/e2e) + 5 live.

## 1.3.2 — 2026-12-26

Second full pass of expanded-v1 (two-pass mean).

- Reran the 129-question expanded suite once (same configured stack/model) and merged
  both pass metric blocks into `expanded_benchmark_results.json` (repeats=2).
- Two-pass mean: answer correctness 0.9801, claim faithfulness 0.8909, groundedness
  1.0000, citation precision 0.8986, refusal correctness 1.0000, Recall@8 1.0000,
  MRR 0.9845, nDCG@8 0.9886, Hit@1 0.9690, 0 generation failures. Per-stratum
  answer correctness: single-fact 0.9844, multi-hop 0.9711, comparative 0.9783.
- Still author-authored, no independent annotation/held-out split; default Recall@8
  remains saturated. Hard subset / candidate-depth results use the earlier single
  retrieval-only pass and are unchanged. Tests remain 391 non-live.

## 1.3.1 — 2026-12-26

Candidate-depth correction and cross-document hard subset for expanded-v1.

- Added `--top-n` to the paper-side retrieval ablation and ran top_n=10/top_n=8
  candidate-depth ablations. `top_n=50` defaults exceed the 43-chunk corpus, so the
  rerank-on vector/hybrid tie cannot be read as evidence about hybrid retrieval;
  tighter pools still tie after reranking, and hybrid no-rerank MRR drops from
  0.9646 to 0.6547/0.6587. Report the tie and pool-size caveat, not a hybrid win.
- Added `expanded_hard_subset.json`: 24 cross-document questions, each with two
  gold documents, verbatim quotes, and required facts; validation extended and one
  integrity test added. Retrieval-only results: Recall@8 0.9792 without rerank or
  with top_n=8 reranking; 1.000 with default top_n=50 reranking. This provides
  non-saturated Recall@8 headroom but not in the default end-to-end config.
- Docs updated; tests: 391 non-live (332 unit + 59 integration/e2e) + 5 live.
  Remaining: grow the corpus beyond 50 chunks / add near-duplicate distractors and
  cross-doc gold sets for a non-saturated default end-to-end suite; no new answer
  generation pass was run on the hard subset.

## 1.3.0 — 2026-12-26

Expanded evaluation suite (separate from the committed 57-question baseline).

- Added `expanded-v1`: 24 documents (8 default seed + 2 graph demo + 14 new topic
  docs), 43 chunks, and 129 questions (64 single-fact, 26 multi-hop, 23 comparative,
  16 unanswerable). The dataset is `expanded_benchmark.json` (version 3) with a
  24-document manifest and `corpus_sha256`; the original 57 entries are retained
  unchanged. Added strict label-integrity validation for the 64 new answerable labels.
- `EvaluationService` / `load_dataset` / `dataset_hash` accept an explicit dataset
  path/version while keeping zero-argument default behavior for the baseline gate.
- One full 129-question pass: answer correctness 0.9823, claim faithfulness 0.8844,
  groundedness 1.0000, citation precision 0.8943, refusal correctness 1.0000,
  Recall@8 1.0000 (still saturated), MRR 0.9823, 0 generation failures. Per stratum:
  single-fact 0.9844, multi-hop 0.9808, comparative 0.9783 answer correctness.
- 4-cell retrieval-only ablation (113 answerable): reranking improves MRR from
  0.9590/0.9646 to 0.9823 for vector/hybrid; document Recall@8 stays 1.0000.
  A 60-question routing pilot reached 0.9667 category accuracy and tool F1; the two
  failures are both “which department … belongs to” questions misrouted to SQL.
- Added seed/validate/eval scripts, 3 integrity tests, and docs. Tests: 390 non-live
  (331 unit + 59 integration/e2e) + 5 live. Known limits: one full pass (not two
  repeats), no independent human annotation/held-out split, RAG-only; retrieval
  recall remains saturated. Paper files remain in the separate paper repository.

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
