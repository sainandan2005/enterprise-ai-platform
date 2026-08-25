# Frequently Asked Questions

### Why FastAPI?
Async-first, typed validation with Pydantic, auto OpenAPI docs, and a huge AI ecosystem — matches the architecture's "stable interfaces" principle.

### Why Qdrant?
Purpose-built vector store with payload filtering, hybrid search support, self-hosting, and a clean async Python client. pgvector was considered but the project deliberately separates structured data from vector search.

### Why Neo4j?
Relationship reasoning (reporting lines, project ownership, tech dependencies) is the platform's GraphRAG pillar — graph traversal beats document retrieval for multi-hop questions.

### Why Hybrid Search?
Semantic + BM25 lexical complements: exact identifiers ("RAG-101"), error codes, and rare product names match better with keywords; meaning matches better with vectors. RRF merges the two without score calibration.

### Why LangGraph?
Explicit stateful workflows (classify → plan → execute → aggregate) instead of ad-hoc chains: deterministic branching, tool orchestration, retry support, and inspectable state.

### Why GraphRAG?
Questions like "who manages the RAG Platform?" are structural — they need edge traversal, not similarity. GraphRAG supplies validated Cypher read-only retrieval from Neo4j.

### Why MCP?
Standardizes how AI clients call tools (discoverable interfaces, loose coupling). The platform ships RAG/SQL/Graph/Filesystem MCP servers on the Python SDK.

### Why separate embedding and reranker services?
Isolation: swapping BGE for another model only touches one container + one config value; backend stays lightweight and model-agnostic; batch processing lives beside the model.

### Why Context Engineering?
The quality of the context determines answer quality. Dedupe, ordering, trimming, and citations are a dedicated subsystem — the LLM never receives raw retrieval output.

### Why not fine-tune or send the whole document to the LLM?
Token cost, latency, and hallucination risk. Retrieval narrows to the most relevant chunks; the LLM reasons over that focused context. Fine-tuning can't fix retrieval gaps.

### Why metadata filtering?
Security-by-design: `allowed_roles` + `security_level` on every chunk, enforced at the Qdrant filter layer so unauthorized content never reaches context — least privilege before the LLM.

### How is security enforced?
JWT auth, RBAC gates on routes, document metadata filters, read-only SQL/Cypher validation, sandboxed filesystem access, per-call MCP identity resolution, and secrets only via `.env`.

### How are retrieval metrics calculated?
Recall@K / Precision@K / MRR / nDCG over the evaluation dataset; groundedness, citation coverage, and hallucination flags over generated answers — deterministic, stored per run in PostgreSQL.
