# Implementation Notes & Documented Deviations

This file records where the implementation makes a deliberate choice that a
reader of the SRS might not expect. The specs remain the source of truth for
*requirements*; this page explains *how* each requirement was realized and any
intentional deviations.

---

## The LLM endpoint is configurable from `.env`

`GroqLLM` calls an OpenAI-compatible `/chat/completions` endpoint. The base URL
comes from `LLM_BASE_URL` and defaults to Groq; `GROQ_API_KEY` and `GROQ_MODEL`
keep their historical names but hold the active provider's key and model. This
lets a developer test another compatible provider without touching code:

```dotenv
LLM_BASE_URL=https://api.tokenrouter.com/v1
GROQ_API_KEY=<provider key>
GROQ_MODEL=<provider model id>
```

Both regular completions and streaming use the same endpoint. The evaluation
config snapshot records a non-default `generation_base_url`, so a run on another
provider changes the config fingerprint and cannot silently compare against the
Groq baseline. Groq-specific rate-limit behavior (the 429 retry policy) remains
the default; other providers may need their own throttling policy.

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
