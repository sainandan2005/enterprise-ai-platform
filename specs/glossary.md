# Glossary

| Term | Meaning |
|---|---|
| Chunk | A searchable text unit derived from a document, stored as a Qdrant point with a vector and metadata |
| Parent–Child retrieval | Search on small child chunks; expand to the parent section for the LLM prompt |
| Hybrid Search | Fusion (RRF) of vector-similarity ranking and keyword matching |
| HyDE | Hypothetical-Document Embedding: expands a query with an imagined answer passage to bias retrieval |
| Context Engineering | Deterministic assembly of the LLM prompt's evidence block from re-ranked candidates |
| RRF | Reciprocal Rank Fusion — score = Σ 1/(k + rank), merges ranked lists without score calibration |
| MRR | Mean Reciprocal Rank — average of 1/rank of the first relevant item per query |
| nDCG | Normalized Discounted Cumulative Gain — graded-relevance ranking quality |
| Reranker | Cross-encoder that re-scores retrieved candidate chunks for precision before context assembly |
| MCP | Model Context Protocol — standard interface for AI clients to invoke external tools |
| Security Level | Public / Internal / Confidential / Restricted filter on chunk metadata |
| Allowed Roles | RBAC list on each chunk; unauthorized roles never see the chunk |
| Source of Truth First | Routing rule: structured questions to SQL, documents to RAG, relationships to GraphRAG |
| Citation | Reference (document title, section, page, excerpt) attached to evidence shown to the user |
| Explainability | `/retrieval/explain/{request_id}` — per-request retrieval trace for debugging |
