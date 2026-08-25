# Implementation Notes & Documented Deviations

This file records where the implementation makes a deliberate choice that a
reader of the SRS might not expect. The specs remain the source of truth for
*requirements*; this page explains *how* each requirement was realized and any
intentional deviations.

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

## Embedding dimension is verified at startup

On boot the backend queries the embedding service's `/health`, which reports
the true dimension of the loaded model, and compares it with
`EMBEDDING_DIMENSION`. A mismatch aborts startup with an explicit error.
Rationale: a model swap that changes dimensionality would otherwise embed new
documents into a Qdrant collection built for another space — retrieval quality
collapses silently. Failing fast turns that into a configuration error at
deploy time. If the service is not yet up during backend startup, the check
is skipped (readiness endpoints report service state instead).

## Demo seed passwords

Seed accounts use `SEED_DEFAULT_PASSWORD` + `-<role>` suffixes (e.g.
`...-administrator`). The variable must be set in `.env`; there is no usable
default. Seed re-runs heal stale passwords to the current scheme instead of
skipping existing users.
