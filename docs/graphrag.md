# Document-driven GraphRAG (opt-in)

The platform has two independent sources of Neo4j facts:

1. **Demo seed** — `SEED_CYPHER` in `backend/app/graph/__init__.py`, merged by `python -m app.seed`. It is a fixed org chart and is not derived from documents.
2. **Document-derived graph** — opt-in extraction from uploaded/reindexed document chunks. It writes entities and relationships into the same Neo4j labels/relationship types, with **document, chunk, and evidence provenance** on every derived relationship. This is the real GraphRAG capability described here.

`GRAPH_EXTRACTION_ENABLED` defaults to **false** because extraction makes one LLM call per chunk. Set it to `true` (and restart the backend) to have uploads and reindexes update the graph.

## What happens on upload / reindex

```text
POST /api/v1/documents (or POST /documents/{id}/reindex)
  → IngestionService parses → chunks → embeds → upserts Qdrant → commits Document row
  → IngestionService._sync_graph(document, chunks)
  → GraphIngestionService.index_document()
      1. GraphExtractor calls the configured LLM once per chunk (temperature 0)
      2. parse_extraction() validates ontology + verbatim evidence + endpoint types
      3. Neo4j transaction:
           delete edges WHERE source_document_id = document.id
           MERGE Employee / Department / Project / Technology nodes by name
           MERGE relationships keyed by (source_document_id, source_chunk_id)
           SET evidence, extraction_version, source_document_title,
               source_document_version, extracted_at
  → document remains indexed even if graph extraction fails (warning logged; reindex to retry)
```

- Extraction happens **before** the graph is mutated; the delete-old + write-new sequence runs in one Neo4j transaction, so a failed extraction or failed write keeps the previous graph generation.
- Ingestion is **best-effort** for the graph: a document that embedded successfully is not lost because the LLM/graph is unavailable. Reindex the document to retry.
- Reindex replaces that document's derived edges. Deletion of a document removes all derived edges with that `source_document_id` **before** deleting its vectors; a graph cleanup failure aborts the delete instead of leaving orphaned facts.
- Seed edges have no `source_document_id` and are never deleted or overwritten by extraction/deletion. Extracted employee/technology nodes merge with seed nodes by exact name (for example `PostgreSQL`).
- Nodes are canonical by label + exact name; derived relationships carry provenance, so the same triple asserted by two documents gives two edges, one per document/chunk. Seed edges and extracted edges for the same triple can coexist.

## Ontology (fixed for this reference feature)

| Entity | Name key | Optional properties |
|---|---|---|
| Employee | name | email (only if stated in the chunk) |
| Department | name | — |
| Project | name | — |
| Technology | name | — |

| Relationship | Allowed endpoints |
|---|---|
| `REPORTS_TO` | Employee → Employee |
| `MANAGES` | Employee → Department or Employee → Project |
| `BELONGS_TO` | Employee → Department |
| `WORKS_ON` | Employee → Project |
| `USES` | Project → Technology |
| `DEPENDS_ON` | Project → Technology |

Extraction prompt rules: only facts explicitly stated in the chunk (no inference from job titles), exact names, and **every relationship must include a verbatim evidence substring copied from the chunk**. `parse_extraction()` re-checks entity names, endpoint types, allowed types, and evidence containment in code; unsupported items are dropped.

Derived relationship properties:

```text
source_document_id, source_chunk_id, evidence, extraction_version,
source_document_title, source_document_version, extracted_at
```

The query prompt (`app/tools/graph_tool.py`) now asks the LLM to return those provenance columns; `format_graph_result()` prints every returned column (up to 25 records). The demo graph seed rows simply have no provenance properties.

## Try it: relationship-rich demo corpus

The default eight-document seed corpus is unchanged (its baseline depends on it). Two relationship-rich demo documents live in `backend/app/graph/demo_docs/` with gold entities/triples/questions in `gold.json`:

- `org_directory.md` — Data Engineering leadership/team: Maya Rao, Arjun Patel, Sofia Martinez, Liam Chen, Priya Shah; Data Engineering department; Data Platform and Customer Insights projects.
- `project_portfolio.md` — project management, assignments, technology `USES` / `DEPENDS_ON` facts.

With the stack running and an LLM configured:

```powershell
cd backend
.venv\Scripts\python.exe scripts\seed_graph_demo.py   # ingest demo docs + extract graph
.venv\Scripts\python.exe scripts\eval_graph_demo.py   # extraction precision/recall/F1 vs gold
.venv\Scripts\python.exe scripts\eval_graph_qa.py     # 6 relationship questions through GraphRAGTool
```

`seed_graph_demo.py` forces `GRAPH_EXTRACTION_ENABLED=true` for that process. It ingests through the normal `IngestionService`, so the documents are also searchable by `enterprise_rag`. **Delete the two demo documents through the API/UI when done** to remove their vectors and derived edges and return to the eight-document baseline corpus. (The main 57-question baseline records only the dataset hash/config; adding the demo docs changes retrieval corpus and live results.)

### Observed run (2026-12-24)

With `deepseek/deepseek-v4.1-flash-1214-free` through the configured OpenAI-compatible endpoint:

- 2 documents, 5 chunks (3 + 2), one extraction call per chunk.
- Entities: 12 predicted / 12 gold → precision 1.000, recall 1.000, F1 1.000.
- Relationships: 22 unique triples predicted / 22 gold → precision 1.000, recall 1.000, F1 1.000 (27 per-document edges: duplicates across the two docs are expected).
- Neo4j after seed + extraction: 23 nodes, 43 edges; 27 derived edges with provenance (14 org + 13 portfolio).
- GraphRAG QA: 6/6 gold questions returned all expected facts (generated Cypher included provenance columns).
- Example derived row: `Arjun Patel —BELONGS_TO→ Data Engineering`, document `graph-demo-org-directory`, chunk `0bb496ab…`, evidence “Arjun Patel is a Staff Data Engineer and belongs to the Data Engineering department.”

This is a small, curated, self-authored demo built to exercise the pipeline — not a general extraction benchmark. Re-run the scripts to get current numbers; models/services can change.
Recorded run: [`backend/tests/evaluation/graph_demo_results.json`](../backend/tests/evaluation/graph_demo_results.json).

## Limitations of this feature

- **Opt-in, not always-on.** `GRAPH_EXTRACTION_ENABLED=false` by default; extraction costs one LLM call per chunk and adds latency to upload/reindex. There is no background job queue or retry worker; reindex the document to retry.
- **Fixed demo ontology.** Only the four entity labels and six relationship types above are extracted. New entity types/relationships require prompt + validation changes. Extraction is not open-domain GraphRAG.
- **Exact-name entity resolution only.** `Maya Rao` and `maya rao`/`Maya R.` do not merge; names must match seed nodes exactly to share a node. Email is optional and only kept when present in the chunk. No dedupe alias store.
- **Orphan nodes are not garbage-collected.** Deletion/reindex removes derived edges, but entity nodes that no longer participate in any relationship remain in Neo4j (they may still be seed nodes).
- **Seed graph is still a separate hardcoded demo graph.** Records returned by a relationship query may combine seed edges and document-derived edges; seed data is not derived from uploads. The demo seed remains for the original benchmark/questions.
- **No graph-level citations.** `citations`/`groundedness` still come only from `enterprise_rag` sources. Graph rows carry provenance (`source_document_id`, `source_chunk_id`, `evidence`) in the prompt/tool result, but there are no `Citation` objects or `[Source N]` markers for graph-only facts. Relationship queries also run `enterprise_rag`, so relevant document context may still be cited.
- **Not role-scoped.** As with the existing SQL/Graph tools, any authenticated user can ask natural-language relationship questions; Neo4j has no row/node ACLs and derived edges inherit that gap. Do not use the feature with restricted documents until graph access control is added.
- **Lexical Cypher guard remains.** `validate_cypher` is prefix/regex based; the prompt asks for provenance and `LIMIT 25`, `format_graph_result()` caps output, but the guard does not enforce a LIMIT or provenance. Raw Cypher via `POST /api/v1/graph/search` (`echo_cypher`) is Administrator-only.
- **Best-effort ingestion semantics.** Graph extraction failure leaves the document indexed with a warning; the previous graph generation is retained. Reindex to retry. A failure after a successful extraction but before the transaction commit rolls back the graph mutation.
- **Deleting seed documents:** the seed documents are separate from the graph seed; deleting them does not touch `SEED_CYPHER` edges. Deleting graph-demo docs removes only their derived edges.
- **No graph-specific benchmark in the baseline gate.** The 57-question benchmark still has only `enterprise_rag` expected tools; the demo extraction/QA results are a separate optional evaluation, not part of the committed baseline or CI.

## Code map

| Topic | File |
|---|---|
| Extraction prompt, ontology, parsing/validation | `backend/app/graph/extraction.py` |
| Neo4j write/delete + provenance + transaction call | `backend/app/graph/ingestion.py` |
| Neo4j client + transaction + demo seed | `backend/app/graph/__init__.py` |
| Ingestion hooks (upload/reindex) | `backend/app/rag/ingestion.py` (`_sync_graph`) |
| Delete hook | `backend/app/api/documents.py` |
| Container wiring | `backend/app/services/__init__.py` |
| GraphRAG prompt/provenance columns | `backend/app/tools/graph_tool.py` |
| Demo docs + gold labels | `backend/app/graph/demo_docs/` |
| Seed/eval scripts | `backend/scripts/seed_graph_demo.py`, `eval_graph_demo.py`, `eval_graph_qa.py` |
| Tests | `backend/tests/unit/test_graph_extraction.py`, `backend/tests/integration/test_graph_extraction_api.py` |
