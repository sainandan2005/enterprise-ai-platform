# Changelog

## 1.0.0 — 2026-08-03

Initial release of the Enterprise AI Platform.

- **Auth**: JWT login/refresh/logout with 5 roles (Administrator, HR, Finance, Engineering, Employee)
- **Documents**: PDF/DOCX/MD/TXT upload, validation, chunking (recursive token strategy), versioned metadata store, reindex, delete
- **Retrieval**: Hybrid Search (semantic + BM25-style keyword, RRF), per-request pipeline trace (`/retrieval/explain`), role- and security-level metadata filtering enforced before context construction
- **AI tools**: SQL tool (read-only validated text-to-SQL), GraphRAG (read-only Cypher on Neo4j), safe arithmetic calculator
- **Agent**: LangGraph classifier → planner → tool executor → aggregator; minimum-tool routing (source-of-truth first)
- **LLM**: Groq (configurable model), streaming chat via SSE
- **MCP servers**: enterprise-rag, sql, graph, filesystem
- **Observability**: structured JSON logs, Prometheus `/metrics`, request tracing hooks, `/admin/status` health matrix
- **Evaluation**: benchmark dataset, Recall@K / Precision@K / MRR / nDCG, historical runs and benchmark comparison
- **Frontend**: Vercel-inspired design system (DESIGN.md), login, chat with citations, documents, admin console, evaluation dashboard
