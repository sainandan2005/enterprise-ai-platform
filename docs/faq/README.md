# Frequently Asked Questions

### Is this production-ready?

No. It is a **reference architecture and portfolio project** — a working, tested
implementation used to reason about architecture, evaluation, and delivery trade-offs.
It is not production-hardened: there is no multi-tenancy, the SQL guard is a lexical
allowlist rather than a read-only database role, the Cypher guard is regex-based, MCP
identity is caller-asserted, observability is partial, and Compose is a
single-workstation topology. See
[Limitations and non-goals](../limitations.md) for the full list.

### Which LLM provider does it use?

None by default. `OpenAICompatibleLLM` talks to any OpenAI-compatible
`/chat/completions` endpoint. Set `LLM_BASE_URL` (the client appends
`/chat/completions`), `LLM_API_KEY` (sent as a Bearer token), and `LLM_MODEL` — all
three are required for LLM-backed features and none has a default. If any is missing,
the first LLM call fails with an `LLMError` naming the unset variables. The application
makes no quota, tier, pricing, or rate-limit-plan assumption: transient HTTP 429
responses are retried using provider hints (`Retry-After`,
`x-ratelimit-reset-tokens`) or bounded backoff, while an advertised daily cap fails
fast. Evaluation snapshots record the generation model and endpoint, so switching
provider or model changes the config fingerprint. The optional LLM judge shares the
endpoint and key, with `EVAL_JUDGE_MODEL` optionally overriding the model id (defaults
to `LLM_MODEL`).

### Why FastAPI?

Async-first, typed validation with Pydantic, auto-generated OpenAPI docs, and a large
AI ecosystem — it fits the architecture's "stable interfaces" principle. Embedding and
reranker are also small FastAPI apps; MCP servers use the MCP Python SDK's `FastMCP`
for stdio tool exposure.

### Why Qdrant?

Purpose-built vector store with payload filtering, self-hosting, and a clean async
Python client. The project deliberately separates structured data (PostgreSQL) from
vector search (Qdrant); hybrid lexical ranking is done in the backend rather than by
Qdrant's built-in sparse vectors.

### Why Neo4j?

Relationship reasoning (reporting lines, project ownership, technology dependencies)
is the platform's GraphRAG pillar. Graph traversal answers structural questions that
document similarity handles poorly. The graph starts empty and is populated only by opt-in document extraction
(`GRAPH_EXTRACTION_ENABLED=true`), which adds provenance-bearing entities and edges
from uploaded chunks. See [GraphRAG](../graphrag.md).

### Why Hybrid Search?

Semantic and BM25 lexical signals complement each other: exact identifiers ("RAG-101"),
error codes, and rare product names match better with keywords; meaning matches better
with vectors. Weighted Reciprocal Rank Fusion merges the two rankings without
calibrating score distributions. Hybrid is the default; `vector` is the only other
built-in strategy, and `keyword` is not separately selectable.

### Why LangGraph?

An explicit state machine (classify → plan → execute tools → aggregate) instead of an
ad-hoc chain: the tool plan is visible, each node has one responsibility, and the
`RetrievalTrace` plus `/retrieval/explain` make decisions inspectable. Transient tool
retries happen inside tool execution, not as a graph cycle. Streaming bypasses the
`aggregate` node and streams the final answer directly from the same tool pipeline.

### Why GraphRAG?

Questions like "who manages the RAG Platform?" are structural — they need edge
traversal, not similarity. Natural-language GraphRAG is ACL-scoped: the LLM plans a
single-hop lookup over the allowed relationship types and the backend runs a validated
template that always applies the caller's `allowed_roles`/`security_rank` predicates;
raw Cypher remains Administrator-only. The graph starts empty; when
`GRAPH_EXTRACTION_ENABLED=true`, document-derived entities/edges with
document/chunk/evidence provenance and ACL properties are written during
upload/reindex. See [GraphRAG](../graphrag.md) and
[Limitations](../limitations.md#security-boundaries).

### Why MCP?

It standardises how AI clients call tools (discoverable interfaces, loose coupling). The
platform ships RAG / SQL / Graph / Filesystem MCP servers over **stdio** using the MCP
Python SDK. They are local processes that use the application container in-process —
not containers, not REST clients. Identity is supplied by the caller via `user_email`
and is not authenticated with Bearer tokens; treat them as trusted-local integrations.

### Why separate embedding and reranker services?

Isolation: swapping or scaling a model touches one service and a config value rather
than the backend; the backend stays lightweight; batch inference lives beside the
model. Both are FastAPI services exposing `/health` plus `/embed` or `/rerank`.

### Why Context Engineering?

Context quality drives answer quality. Dedupe, ordering, token/chunk limits, and
`[Source N]` citations are a dedicated subsystem, so the model receives a bounded,
labelled evidence block plus supplementary tool results — not raw retrieval output.

### Why not fine-tune or send the whole document to the LLM?

Token cost, latency, and hallucination risk. Retrieval narrows to the most relevant
chunks; the model reasons over that focused context. Fine-tuning cannot fix retrieval
gaps.

### Why metadata filtering?

Security-by-design for documents: `allowed_roles` and a per-role `security_rank`
ceiling live on every chunk and are enforced in the Qdrant filter for both semantic and
keyword candidate queries, so unauthorized chunks never reach the prompt. This covers
document retrieval only. Natural-language GraphRAG applies the same role/security
predicates to derived graph edges through its template; SQL result rows are not
role-scoped.

### How is security enforced?

JWT auth with rotating refresh tokens (revoked on logout), RBAC route guards, Qdrant
metadata filters for document retrieval mirrored by the document list/get endpoints,
a tokenizer + business-table allowlist SQL guard with `LIMIT` clamping (raw SQL is
Administrator-only), raw-Cypher regex validation (Administrator-only), ACL-scoped natural-language GraphRAG
single-hop templates, an `is_relative_to` upload-root check for filesystem reads,
caller-asserted MCP identity resolved to a least-privilege fallback, and secrets only
via `.env`. Missing pieces include rate limiting, password-reset token revocation,
row-level scoping of SQL results (and aggregates/multi-hop GraphRAG), and real MCP
authentication. See
[Limitations § Security boundaries](../limitations.md#security-boundaries).

### Does it remember conversations?

No. Chat messages, citations, and conversations are persisted and can be listed, read,
and deleted, but prior turns are not sent to the model. Each question is classified and
answered independently.

### How are retrieval metrics calculated?

Document retrieval is scored against expected document IDs: Precision@K, Recall@K,
Hit@1, Hit@3, MRR, nDCG@K (K=8). Chunk retrieval is scored against verbatim gold
quotes: a chunk is relevant when it contains a quote, and chunk nDCG credits each gold
quote once at the rank of the first covering chunk. Answer quality adds deterministic
required-fact coverage, claim faithfulness, groundedness, and citation precision/recall;
abstention and agent tool-choice metrics cover the rest. The dataset is 57
hand-checked questions (49 answerable, 8 unanswerable) over 8 seeded documents, and
runs are stored in PostgreSQL with config and dataset fingerprints. See
[Evaluation](../evaluation/README.md).

### Does CI run the evaluation?

CI runs the deterministic metric/planner tests and replays the **recorded** baseline
(`eval_gate.py --metrics-file tests/evaluation/baseline.json --check-only`). It does
not run the live LLM benchmark or gate on live metrics; that is a manual step against
a running stack and seeded corpus. The committed baseline was re-recorded on 2026-12-17
with `--repeats 2` on the configured stack after the metric and provider-neutral config
changes; re-record it on your own endpoint/model/dataset before gating a live run there.

### Does a fresh `docker compose up` give me a searchable corpus?

Yes for document questions. The seeder creates demo users and business rows and
chunks/embeds/indexes the eight sample documents into Qdrant when the embedding service
and Qdrant are reachable. It does not seed Neo4j; relationship questions need document
extraction (`GRAPH_EXTRACTION_ENABLED=true`) or the opt-in relationship-rich demo corpus. Compose waits for the
model services to be healthy before starting the backend, so the normal path produces
a searchable corpus; re-running the seeder is idempotent and fills missing vectors.
If indexing was skipped because infra was unavailable, re-run `python -m app.seed`.
Existing demo passwords are never reset by seeding; see
[Limitations § Seeding and demo data](../limitations.md#seeding-and-demo-data).
