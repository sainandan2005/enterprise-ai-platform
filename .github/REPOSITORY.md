# Repository Metadata (suggestions)

**Description:** Reference architecture for enterprise RAG — LangGraph orchestration,
hybrid retrieval with reranking, GraphRAG/SQL/MCP tools, Next.js UI, and a
57-question evaluation harness. Portfolio project, not production-hardened.

**Topics:** `rag`, `retrieval-augmented-generation`, `hybrid-search`, `evaluation`,
`langgraph`, `fastapi`, `nextjs`, `qdrant`, `neo4j`, `postgresql`, `graphrag`, `mcp`,
`reranking`, `embeddings`, `docker-compose`, `reference-architecture`, `portfolio-project`

Notes:

- "Reference architecture / portfolio project" is deliberate framing; avoid
  "production-ready" or "production-grade".
- Do not list `chroma` or `openai-api` as topics — the stack uses Qdrant, Neo4j,
  PostgreSQL, and an operator-configured OpenAI-compatible chat endpoint (via
  `LLM_BASE_URL`, `LLM_API_KEY`, `LLM_MODEL`; no vendor or model default), not Chroma or
  the OpenAI API specifically.
- Keep the description provider-neutral: do not name an LLM vendor, model id, quota, or
  pricing assumption; the project makes none.
- Do not claim conversation memory, standalone keyword retrieval, Bearer-authenticated
  MCP, or CI live-metric gating; see [`docs/limitations.md`](../docs/limitations.md).
