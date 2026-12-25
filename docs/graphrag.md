# Document-driven GraphRAG (opt-in)

The graph has **one source: document-derived extraction**. Neo4j starts empty — there is **no hardcoded demo graph seed** and `python -m app.seed` never touches Neo4j.

`GRAPH_EXTRACTION_ENABLED` defaults to **false** because extraction makes one LLM call per chunk. Set it to `true` (and restart the backend) to have uploads and reindexes populate the graph.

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
               source_document_version, extracted_at,
               allowed_roles, security_rank
  → document remains indexed even if graph extraction fails (warning logged; reindex to retry)
```

- Extraction happens **before** the graph is mutated; the delete-old + write-new sequence runs in one Neo4j transaction, so a failed extraction or failed write leaves the previous graph generation intact.
- Ingestion is **best-effort** for the graph: a document that embedded successfully is not lost because the LLM/graph is unavailable. Reindex the document to retry.
- Reindex replaces that document's derived edges. Deletion of a document removes all derived edges with that `source_document_id` **before** deleting its vectors; a graph cleanup failure aborts the delete instead of leaving orphaned facts.
- Nodes are canonical by label + exact name; derived relationships carry provenance, so the same triple asserted by two documents gives two edges, one per document/chunk.
- The graph contains only document-derived relationships. Every relationship should carry `source_document_id`, `source_chunk_id`, and evidence; a direct manual write to Neo4j would be the only source without those properties.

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
allowed_roles, security_rank,
source_document_id, source_chunk_id, evidence, extraction_version,
source_document_title, source_document_version, extracted_at
```

ACL properties are copied from the document at extraction time (same `allowed_roles` and `security_rank` mapping as Qdrant; see Access control below). `format_graph_result()` prints every returned column (up to 25 records).

## Access control

Natural-language GraphRAG is **ACL-scoped**. The LLM no longer writes Cypher for it:

1. The LLM only returns a validated JSON **plan**: one or more allowed relationship types, the named entity, and a direction (`incoming`, `outgoing`, or `both`).
2. `build_relationship_query()` builds a fixed, parameterised Cypher template. The template **always** includes:
   `AND $role IN r.allowed_roles AND r.security_rank <= $max_rank` on the matched relationship.
3. The caller's role and security ceiling come from the authenticated `UserProfile` (or the resolved MCP user email). They are bound as parameters; the entity name is bound as `$entity_name` and never interpolated.
4. Edges with no ACL properties (legacy/manual writes) **fail closed** for natural-language queries. Reindex after enabling ACL support (or clear/re-extract) to populate them.
5. `LIMIT 25` is enforced in the template, not just requested from the model.

`GraphRAGTool.execute()` (raw Cypher) is **Administrator-only** in both REST (`POST /api/v1/graph/search` with `echo_cypher`) and MCP (`run_read_only_cypher`); the tool itself now enforces the role check. Raw Cypher is the break-glass path and bypasses the template ACL; the natural-language path does not.

This is one-hop template lookup, not arbitrary graph querying: questions needing multi-hop traversal, counting, aggregation, or an entity not named in the question return no graph rows (the agent still runs `enterprise_rag` for relationship queries). Node visibility is derived from visible edges — there are no separate node ACLs, so a node name appears only when reached through an allowed relationship. MCP identity is still caller-asserted (the resolved profile drives ACL, but a caller can claim another email); MCP is a local integration, not an auth boundary.

## Try it: relationship-rich demo corpus

The default eight-document seed corpus is unchanged (its baseline depends on it) and the default stack has an **empty Neo4j graph**. Two relationship-rich demo documents live in `backend/app/graph/demo_docs/` with gold entities/triples/questions in `gold.json`:

- `org_directory.md` — Data Engineering leadership/team: Maya Rao, Arjun Patel, Sofia Martinez, Liam Chen, Priya Shah; Data Engineering department; Data Platform and Customer Insights projects.
- `project_portfolio.md` — project management, assignments, technology `USES` / `DEPENDS_ON` facts.

With the stack running and an LLM configured:

```powershell
cd backend
.venv\Scripts\python.exe scripts\seed_graph_demo.py   # ingest demo docs + extract graph
.venv\Scripts\python.exe scripts\eval_graph_demo.py   # extraction precision/recall/F1 vs gold
.venv\Scripts\python.exe scripts\eval_graph_qa.py     # 6 relationship questions through GraphRAGTool
```

`seed_graph_demo.py` forces `GRAPH_EXTRACTION_ENABLED=true` for that process. It ingests through the normal `IngestionService`, so the documents are also searchable by `enterprise_rag`. **Delete the two demo documents through the API/UI when done** to remove their vectors and derived edges; the graph returns to empty (nodes may remain as orphans until cleared manually). The main 57-question baseline records only the dataset hash/config; adding the demo docs changes retrieval corpus and live results.

### Observed run (2026-12-25)

With Neo4j cleared first (no demo seed), `deepseek/deepseek-v4.1-flash-1214-free` through the configured OpenAI-compatible endpoint:

- 2 documents, 5 chunks (3 + 2), one extraction call per chunk.
- Entities: 12 predicted / 12 gold → precision 1.000, recall 1.000, F1 1.000.
- Relationships: 22 unique triples predicted / 22 gold → precision 1.000, recall 1.000, F1 1.000 (27 per-document edges: duplicates across the two docs are expected).
- Neo4j after extraction: **12 nodes, 27 edges — all 27 with provenance; 0 edges without provenance**; no seed nodes/edges.
- GraphRAG QA: 6/6 gold questions returned all expected facts (template queries returned provenance columns).
- ACL live check on the same docs (`allowed_roles = ["Administrator", "Engineering"]`): “Who reports to Maya Rao?” returned **3 rows for Administrator and Engineering, 0 for HR and Employee**; raw Cypher returned **403** for Engineering and HR.
- Then the two demo docs were deleted: derived edges went to 0, Qdrant returned to 24 points / 8 default documents; remaining orphan nodes were cleared manually.
- Example derived row: `Arjun Patel —BELONGS_TO→ Data Engineering`, document `graph-demo-org-directory`, chunk `0bb496ab…`, evidence “Arjun Patel is a Staff Data Engineer and belongs to the Data Engineering department.”

This is a small, curated, self-authored demo built to exercise the pipeline — not a general extraction benchmark. Re-run the scripts to get current numbers; models/services can change.
Recorded run: [`backend/tests/evaluation/graph_demo_results.json`](../backend/tests/evaluation/graph_demo_results.json).

## Limitations of this feature

- **Opt-in, not always-on.** `GRAPH_EXTRACTION_ENABLED=false` by default; extraction costs one LLM call per chunk and adds latency to upload/reindex. There is no background job queue or retry worker; reindex the document to retry.
- **Fixed demo ontology.** Only the four entity labels and six relationship types above are extracted. New entity types/relationships require prompt + validation changes. Extraction is not open-domain GraphRAG.
- **Exact-name entity resolution only.** `Maya Rao` and `maya rao`/`Maya R.` do not merge; names must match exactly to share a node. Email is optional and only kept when present in the chunk. No dedupe alias store.
- **The graph starts empty and is document-only.** There is no demo seed graph to mix in. Deleting the default seed documents does not affect the graph.
- **Orphan nodes are not garbage-collected.** Deletion/reindex removes derived edges, but entity nodes that no longer participate in any relationship remain in Neo4j until cleared manually.
- **No graph-level citations.** `citations`/`groundedness` still come only from `enterprise_rag` sources. Graph rows carry provenance (`source_document_id`, `source_chunk_id`, `evidence`) in the prompt/tool result, but there are no `Citation` objects or `[Source N]` markers for graph-only facts. Relationship queries also run `enterprise_rag`, so relevant document context may still be cited.
- **Graph ACL scope is intentionally narrow but real.** Natural-language lookup is ACL-scoped through fixed single-hop templates (`allowed_roles` + `security_rank` on each relationship). It does **not** support counts/aggregates or multi-hop questions; there are no separate node ACLs (visibility comes from allowed edges); legacy/manual edges without ACL properties are hidden; Administrator raw Cypher is a break-glass bypass; MCP identity remains caller-asserted. SQL results are still unscoped.
- **Raw Cypher guard remains lexical.** `validate_cypher` is prefix/regex based; raw Cypher is Administrator-only in REST and MCP. Natural-language lookup never executes LLM-written Cypher; it uses the validated template with bound parameters and enforced `LIMIT 25`.
- **Best-effort ingestion semantics.** Graph extraction failure leaves the document indexed with a warning; the previous graph generation is retained. Reindex to retry. A failure after a successful extraction but before the transaction commit rolls back the graph mutation.
- **No graph-specific benchmark in the baseline gate.** The 57-question benchmark still has only `enterprise_rag` expected tools; the demo extraction/QA results are a separate optional evaluation, not part of the committed baseline or CI.

## Code map

| Topic | File |
|---|---|
| Extraction prompt, ontology, parsing/validation | `backend/app/graph/extraction.py` |
| Neo4j write/delete + provenance + transaction call | `backend/app/graph/ingestion.py` |
| Neo4j client + transaction (no demo seed) | `backend/app/graph/__init__.py` |
| Ingestion hooks (upload/reindex) | `backend/app/rag/ingestion.py` (`_sync_graph`) |
| Delete hook | `backend/app/api/documents.py` |
| Container wiring | `backend/app/services/__init__.py` |
| GraphRAG plan prompt, ACL templates, raw-Cypher admin gate | `backend/app/tools/graph_tool.py` |
| Demo docs + gold labels | `backend/app/graph/demo_docs/` |
| Seed/eval scripts | `backend/scripts/seed_graph_demo.py`, `eval_graph_demo.py`, `eval_graph_qa.py` |
| Tests | `backend/tests/unit/test_graph_extraction.py`, `test_graph_acl.py`, `backend/tests/integration/test_graph_extraction_api.py`, `test_graph_acl_api.py` |
