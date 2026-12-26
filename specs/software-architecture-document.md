# Software Architecture Document (SAD)

**Project:** Enterprise AI Platform

**Version:** 1.0 (Draft)

**Status:** Under Development

---

# Document Information

| Field             | Value                                |
| ----------------- | ------------------------------------ |
| Project           | Enterprise AI Platform               |
| Document          | Software Architecture Document       |
| Version           | 1.0                                  |
| Status            | Draft                                |
| Intended Audience | Developers, AI Engineers, Architects |
| Last Updated      | TBD                                  |

---

# 1. Introduction

## 1.1 Purpose

This document defines the software architecture for the Enterprise AI Platform.

It serves as the authoritative technical blueprint for the project and describes how the system is organized, how its components interact, and the engineering principles that govern its design.

The platform is intentionally designed to resemble a modern enterprise AI system rather than a proof-of-concept chatbot. Every architectural decision prioritizes maintainability, extensibility, observability, and objective evaluation.

This document is the primary reference for implementation and should be consulted before any feature is developed.

---

## 1.2 Scope

The Enterprise AI Platform is a modular AI system capable of answering questions using multiple knowledge sources while automatically selecting the most appropriate retrieval strategy.

The platform combines:

* Enterprise Retrieval-Augmented Generation (RAG)
* Hybrid Retrieval
* SQL-based Retrieval
* GraphRAG
* Agentic AI
* Model Context Protocol (MCP)

The system is designed to support experimentation with different retrieval techniques while maintaining a stable overall architecture.

---

## 1.3 Objectives

The platform has four primary objectives.

### Objective 1 — Enterprise AI Assistant

Provide an intelligent assistant capable of answering questions using:

* Enterprise documents
* Structured databases
* Knowledge graphs
* Tool integrations

while selecting the appropriate data source for each query.

---

### Objective 2 — AI Retrieval Research Platform

Allow engineers to evaluate and compare retrieval strategies such as:

* Hybrid Search
* Parent–Child Retrieval
* Query Rewriting
* Query Expansion
* Multi-Query Retrieval
* HyDE
* Re-ranking
* GraphRAG

using objective benchmarks and evaluation datasets.

---

### Objective 3 — Enterprise Engineering Showcase

Demonstrate modern AI engineering practices including:

* Clean Architecture
* Docker-first deployment
* Modular services
* Context Engineering
* Agent orchestration
* Observability
* Evaluation pipelines
* Security-aware retrieval

---

### Objective 4 — Educational Platform

Provide a codebase that explains not only **how** enterprise AI systems are built, but also **why** specific architectural decisions were made.

The project should remain approachable for learning while reflecting real-world engineering patterns.

---

# 2. Architectural Vision

The platform is built around one central idea:

> **An LLM should never be treated as the entire system. It is one component within a larger AI platform.**

The system separates responsibilities into specialized components.

* Retrieval finds relevant information.
* Databases provide authoritative structured data.
* Knowledge graphs enable relationship-based reasoning.
* Agents orchestrate workflows.
* MCP standardizes tool integration.
* The LLM synthesizes the final response.

This separation allows each subsystem to evolve independently without requiring changes to the rest of the platform.

---

# 3. Architectural Principles

The following principles guide every design decision.

## 3.1 Separation of Concerns

Each service is responsible for a single well-defined capability.

Examples include:

* Retrieval
* Embedding generation
* Re-ranking
* Agent orchestration
* SQL access
* Graph traversal

Business logic should never be tightly coupled to infrastructure or AI models.

---

## 3.2 Loose Coupling

Components communicate through stable interfaces rather than concrete implementations.

Examples:

* Embedding providers are interchangeable.
* Retrieval strategies are interchangeable.
* Rerankers are interchangeable.
* LLM providers are interchangeable.
* Tool implementations are hidden behind MCP-compatible interfaces where appropriate.

---

## 3.3 Configuration over Code

Behavior should be configurable whenever practical.

Examples include:

* Chunking strategy
* Embedding model
* Retrieval strategy
* Hybrid search weights
* Reranker
* LLM provider
* Context limits

Changing these values should not require code modifications.

The LLM endpoint is configured entirely through the environment: `LLM_BASE_URL` (any
OpenAI-compatible base URL; the client appends `/chat/completions`), `LLM_API_KEY`
(Bearer key), and `LLM_MODEL` (model id). All three are required for LLM-backed
features and have no defaults. Evaluation config snapshots record the generation model
and endpoint, so switching provider or model changes the config fingerprint and cannot
silently compare against an earlier baseline. The optional LLM judge is controlled by
`EVAL_JUDGE_ENABLED` and may use a different model id via `EVAL_JUDGE_MODEL` (defaults
to `LLM_MODEL`) against the same endpoint and key. No provider quota, tier, pricing, or
rate-limit plan is assumed; transient HTTP 429 responses are retried using provider
hints or a bounded backoff, and an exhausted daily cap fails fast.

---

## 3.4 Observability by Default

Every important pipeline stage should expose:

* Structured logs
* Metrics
* Traces
* Latency measurements
* Error reporting

The platform should make debugging AI systems straightforward.

---

## 3.5 Benchmark-Driven Development

Architectural improvements should be validated using measurable evaluation metrics rather than intuition.

Whenever a retrieval strategy is modified, benchmark results should demonstrate whether the change improved system performance.

---

# 4. High-Level System Overview

At a high level, the platform follows the architecture below.

```text
                User
                  │
                  ▼
             Next.js Frontend
                  │
                  ▼
            FastAPI Backend
                  │
                  ▼
          LangGraph Agent
                  │
                  ▼
          Query Classification
                  │
      ┌───────────┼────────────┐
      ▼           ▼            ▼
 Enterprise RAG   SQL      GraphRAG
      │           │            │
      └───────────┴────────────┘
                  │
                  ▼
          Context Engineering
                  │
                  ▼
              LLM endpoint
                  │
                  ▼
          Final Response
```

Each subsystem performs a specialized task and contributes evidence toward the final answer rather than relying solely on the language model.

---

# 5. Technology Stack

| Layer               | Technology                           |
| ------------------- | ------------------------------------ |
| Frontend            | Next.js                              |
| Backend             | FastAPI                              |
| LLM                 | Any OpenAI-compatible endpoint (configured via LLM_*) |
| Agent Framework     | LangGraph                            |
| Embeddings          | BGE (local)                          |
| Reranker            | BGE Reranker (local)                 |
| Vector Database     | Qdrant                               |
| Relational Database | PostgreSQL                           |
| Graph Database      | Neo4j Community                      |
| Containerization    | Docker & Docker Compose              |
| Observability       | Prometheus + Grafana + OpenTelemetry |

---

# 6. Architectural Constraints

The following constraints apply throughout the project.

* The platform's core must remain runnable locally without a paid managed service; an external LLM endpoint is operator-supplied and optional for retrieval-only development.
* Every major service should be containerized where practical.
* Retrieval logic must remain independent of the chosen LLM.
* The architecture should support future replacement of individual AI components without major refactoring.
* The platform should be suitable for local development on a single developer workstation.
* Every architectural decision should prioritize maintainability over unnecessary complexity.

---

**End of Part 1**

The next section of this document will cover:

* Functional Architecture
* Component Architecture
* Service Architecture
* Request Lifecycle
* Internal Data Flow
* Docker Architecture
* Service Communication
* Design Patterns Used
---

# 7. Functional Architecture

The Enterprise AI Platform is composed of a collection of independent services, each responsible for a specific capability within the overall system.

Rather than implementing a monolithic AI application, the platform follows a modular architecture where every subsystem can evolve independently.

The major functional domains are:

* User Interface
* API Layer
* Agent Layer
* Retrieval Layer
* Knowledge Layer
* AI Layer
* Observability Layer
* Infrastructure Layer

Each domain exposes clearly defined responsibilities and communicates with other domains through stable interfaces.

---

# 8. Component Architecture

The platform consists of the following logical components.

## 8.1 Frontend

Technology:

* Next.js

Responsibilities:

* User authentication
* Chat interface
* Document upload
* Administration
* Evaluation dashboard
* Retrieval visualization
* System monitoring

The frontend contains no AI logic.

Its responsibility is limited to presentation and user interaction.

---

## 8.2 Backend API

Technology:

* FastAPI

Responsibilities:

* Authentication
* Authorization
* Request validation
* Routing
* Session management
* API versioning
* Streaming responses
* Communication with downstream AI services

The backend serves as the orchestration layer between the user interface and the AI platform.

---

## 8.3 Agent Layer

Technology:

* LangGraph

Responsibilities:

* Goal understanding
* Query planning
* Tool selection
* Tool orchestration
* Reflection
* Retry logic
* Result aggregation
* Final response generation

The agent is responsible for deciding **how** a user request should be solved.

It is not responsible for storing knowledge.

---

## 8.4 Retrieval Layer

Responsibilities:

* Query preprocessing
* Metadata filtering
* Hybrid search
* Parent–Child retrieval
* Multi-query retrieval
* Query rewriting
* HyDE
* Re-ranking
* Context assembly

This layer retrieves relevant information without generating answers.

---

## 8.5 Knowledge Layer

The knowledge layer consists of multiple independent data sources.

### Enterprise Documents

Stored in:

* Qdrant

Purpose:

Semantic retrieval over unstructured information.

---

### Structured Data

Stored in:

* PostgreSQL

Purpose:

Provide authoritative structured business data.

Examples:

* Employees
* Departments
* Revenue
* Projects
* Leave balances

---

### Knowledge Graph

Stored in:

* Neo4j

Purpose:

Relationship-based reasoning.

Examples:

* Employee hierarchy
* Project ownership
* Technology dependencies
* Organizational relationships

---

## 8.6 AI Layer

Components:

* Embedding Service
* Re-ranking Service
* LLM endpoint (OpenAI-compatible, external)

The AI layer performs machine learning inference but does not own business logic.

---

## 8.7 Observability Layer

Responsibilities:

* Structured logging
* Metrics
* Distributed tracing
* Health monitoring
* Performance dashboards

Observability is treated as a first-class feature rather than an afterthought.

---

# 9. Service Architecture

The platform is composed of multiple services.

```text
Next.js

↓

FastAPI

↓

LangGraph

↓

┌───────────────────────────────┐
│ Retrieval │ SQL │ Graph │ MCP │
└───────────────────────────────┘

↓

Embedding Service

↓

Reranker Service

↓

LLM endpoint
```

Each service performs one clearly defined responsibility.

Business logic should never depend on implementation details of another service.

---

# 10. Service Responsibilities

## Frontend

Owns:

* User interaction
* UI state
* Visualization
* Authentication screens

Does not own:

* Retrieval
* AI
* Database access

---

## FastAPI

Owns:

* HTTP endpoints
* Security
* Validation
* Request routing

Does not own:

* Embedding generation
* Search algorithms
* Planning

---

## LangGraph Agent

Owns:

* Planning
* Tool orchestration
* Decision making

Does not own:

* Storage
* Authentication
* Persistence

---

## Retrieval Engine

Owns:

* Search
* Ranking
* Context selection

Does not own:

* Response generation

---

## Embedding Service

Owns:

* Document embeddings
* Query embeddings

Does not own:

* Storage
* Search
* Ranking

---

## Reranker Service

Owns:

* Candidate ranking

Does not own:

* Retrieval

---

## LLM Endpoint (OpenAI-compatible, external)

Configured by `LLM_BASE_URL`, `LLM_API_KEY`, and `LLM_MODEL` (all required, no
defaults).

Owns:

* Language generation

Does not own:

* Search
* Planning
* Truth

The language model should never be considered the source of truth.

---

# 11. Request Lifecycle

Every user request follows the same high-level lifecycle.

```text
User

↓

Frontend

↓

FastAPI

↓

Authentication

↓

Agent

↓

Query Classification

↓

Tool Selection

↓

Execute Tool(s)

↓

Context Engineering

↓

LLM

↓

Response

↓

Frontend
```

Every stage should expose logs, metrics, and traces.

---

# 12. Query Classification

Before any retrieval occurs, the platform classifies the incoming request.

Possible categories include:

* Enterprise Document Search
* Structured Data Query
* Relationship Query
* Mathematical Calculation
* Multi-source Query
* General Conversation

The result determines which retrieval strategy and tools should be invoked.

---

# 13. Tool Routing

The platform follows a **Source of Truth First** strategy.

Examples:

Question:

"What was our Q2 revenue?"

↓

SQL

---

Question:

"What is the leave policy?"

↓

Enterprise RAG

---

Question:

"Which manager oversees projects using PostgreSQL?"

↓

GraphRAG

---

Question:

"Compare our Q2 revenue with Apple's Q2 revenue."

↓

SQL

↓

Web Search (future)

↓

Calculator

↓

LLM

---

The agent should invoke only the minimum set of tools required to answer the request.

Avoiding unnecessary tool calls reduces latency, cost, and system complexity.

---

# 14. Design Philosophy

Every request should answer four questions internally:

1. What is the user's intent?
2. Which system is the authoritative source of truth?
3. Which retrieval strategy best matches this request?
4. What is the minimum high-quality context required for the language model?

The objective is not to maximize retrieved information.

The objective is to maximize the quality and relevance of the context supplied to the language model.

---

**End of Part 2**

The next section will define the AI architecture in detail, including:

* Document ingestion
* Chunking framework
* Embedding pipeline
* Qdrant architecture
* Metadata design
* Retrieval pipeline
* Hybrid search
* Re-ranking
* Context engineering
* Prompt construction
---

# 15. AI Architecture

## Overview

The AI subsystem is responsible for transforming raw enterprise knowledge into high-quality context for the language model.

The platform follows the principle:

> **Retrieve narrowly. Generate broadly.**

The language model is responsible only for reasoning over carefully selected context. It is not responsible for searching, ranking, or determining the source of truth.

The AI subsystem is divided into the following stages:

```text
Document Ingestion

↓

Chunking

↓

Metadata Extraction

↓

Embedding

↓

Vector Storage (Qdrant)

↓

Retrieval

↓

Re-ranking

↓

Context Engineering

↓

Prompt Construction

↓

LLM endpoint
```

Each stage is independently replaceable.

---

# 16. Document Ingestion Pipeline

The ingestion pipeline converts raw enterprise documents into searchable knowledge.

## Supported Formats

Initial support:

* PDF
* DOCX
* Markdown
* TXT

Future support:

* HTML
* CSV
* PowerPoint
* Excel
* Confluence exports
* Notion exports

---

## Ingestion Flow

```text
Upload Document

↓

Validation

↓

Parser

↓

Text Extraction

↓

Cleaning

↓

Chunking

↓

Metadata Extraction

↓

Embedding Generation

↓

Qdrant Storage
```

Each stage should expose structured logs and processing metrics.

---

## Document Validation

Validation responsibilities:

* Verify supported file type
* Check file size
* Detect corrupted documents
* Calculate checksum
* Assign unique document ID

Each document should be versioned.

---

## Text Extraction

Responsibilities:

* Preserve paragraphs
* Preserve headings
* Preserve lists
* Preserve tables where practical
* Preserve page references
* Normalize whitespace

Avoid aggressive text cleaning that removes semantic structure.

---

# 17. Chunking Framework

## Philosophy

Chunking is treated as a pluggable strategy rather than a fixed implementation.

All chunkers must implement a common interface.

Example:

```text
ChunkingStrategy

↓

create_chunks(document)

↓

List<Chunk>
```

The ingestion pipeline should not depend on a specific chunking algorithm.

---

## Initial Strategy

Version 1 uses:

### Recursive Token Chunking

Characteristics:

* Token-based
* Configurable chunk size
* Configurable overlap
* Paragraph aware
* Heading aware
* Parent-child mapping

Recommended defaults:

* Chunk size: 512 tokens
* Overlap: 75–100 tokens

These values should be configurable.

---

## Future Strategies

The architecture must support:

* Semantic Chunking
* Markdown Chunking
* Code-aware Chunking
* Parent–Child Chunking
* LLM-assisted Chunking

No changes to downstream retrieval should be required when introducing a new strategy.

---

# 18. Metadata Framework

Every chunk must contain rich metadata.

Minimum metadata:

```json
{
  "document_id": "...",
  "chunk_id": "...",
  "parent_id": "...",
  "title": "...",
  "source": "...",
  "page": 12,
  "section": "...",
  "department": "...",
  "country": "...",
  "language": "en",
  "security_level": "...",
  "allowed_roles": [],
  "created_at": "...",
  "updated_at": "...",
  "version": "...",
  "tags": []
}
```

Metadata should support:

* Security filtering
* Department filtering
* Country filtering
* Versioning
* Parent-child retrieval
* Future personalization

---

# 19. Embedding Framework

## Philosophy

Embedding models should be interchangeable.

The rest of the system should never know which embedding model is currently active.

Example:

```text
EmbeddingProvider

↓

embed(text)

↓

Vector
```

---

## Initial Model

Default:

* BGE Embeddings (local)

Reasons:

* High retrieval quality
* Free
* Local inference
* Widely adopted

---

## Future Models

Possible replacements:

* Nomic Embed
* E5
* BGE-M3
* Future embedding models

Changing models should require configuration changes only.

---

# 20. Embedding Service

Embedding generation is isolated into a dedicated service.

Responsibilities:

* Generate document embeddings
* Generate query embeddings
* Batch processing
* Health checks
* Model management

The service should expose a simple API.

Example:

```text
POST /embed

Request

Text

↓

Response

Embedding Vector
```

This service should not perform retrieval.

---

# 21. Vector Database Architecture

The platform uses:

* Qdrant

Responsibilities:

* Store embeddings
* Metadata filtering
* Approximate nearest-neighbor search
* Collection management

Business data should never be stored in Qdrant.

Structured business data belongs in PostgreSQL.

---

## Qdrant Collections

Initial design:

```text
enterprise-documents

↓

Chunks

↓

Vectors

↓

Payload Metadata
```

Future support may include multiple collections for different knowledge domains.

---

# 22. Retrieval Pipeline

The retrieval subsystem follows a multi-stage architecture.

```text
User Query

↓

Query Classification

↓

Metadata Filter

↓

Query Rewriting

↓

Query Expansion

↓

Multi-Query (optional)

↓

HyDE (optional)

↓

Hybrid Search

↓

Candidate Chunks

↓

Re-ranking

↓

Context Engineering

↓

Prompt Builder
```

Each stage may be enabled or disabled through configuration.

---

# 23. Retrieval Strategy Framework

Retrieval algorithms are interchangeable.

All retrieval implementations should expose a common interface.

Example:

```text
RetrievalStrategy

↓

retrieve(query)

↓

Candidate Chunks
```

Supported strategies:

* Vector Search
* Hybrid Search
* Parent–Child Retrieval
* Graph Retrieval
* Future retrieval strategies

---

# 24. Hybrid Search

Hybrid Search combines:

* Semantic similarity
* Keyword matching

The objective is to improve recall by leveraging the strengths of both approaches.

Typical examples include:

* Error codes
* Product names
* Technical identifiers
* Natural language queries

Hybrid Search should be the default retrieval strategy.

---

# 25. Parent–Child Retrieval

Search is performed over child chunks.

Generation receives expanded parent context.

Pipeline:

```text
Query

↓

Retrieve Child

↓

Resolve Parent

↓

Expand Context

↓

LLM
```

This approach balances retrieval precision with generation context.

The amount of parent context supplied should be configurable to avoid excessive prompt size.

---

# 26. Query Enhancement

The platform supports multiple optional query enhancement techniques.

These include:

* Query Rewriting
* Query Expansion
* Multi-Query Retrieval
* HyDE

These techniques are intended to improve retrieval quality for ambiguous or underspecified user queries.

Each technique must be independently configurable and benchmarked.

---

**End of Part 3**

The next section will cover:

* Re-ranking Framework
* Context Engineering
* Prompt Construction
* SQL Integration
* GraphRAG Architecture
* Agent Architecture
* MCP Integration
---

# 27. Re-ranking Framework

## Philosophy

The purpose of retrieval is to maximize **recall**.

The purpose of re-ranking is to maximize **precision**.

Retrieval should identify a broad set of candidate chunks.

The re-ranker should determine which of those candidates are most relevant to the user's query.

These responsibilities should remain separate.

---

## Re-ranking Pipeline

```text
User Query

↓

Retrieval

↓

Top N Candidate Chunks

↓

Cross Encoder Reranker

↓

Top K Chunks

↓

Context Engineering
```

Typical defaults:

* Retrieval Candidates (N): 50–100
* Final Context Chunks (K): 5–10

Both values should be configurable.

---

## Initial Model

Default:

* BGE Reranker

Reasons:

* High-quality open-source model
* Local inference
* Strong retrieval performance
* No external API dependency

---

## Future Models

The architecture should support replacing the reranker with:

* ColBERT-based rerankers
* Cohere-style rerankers
* Future cross encoders

The retrieval pipeline must remain unchanged.

---

## Reranker Interface

Example:

```text
Reranker

↓

rerank(query, candidates)

↓

Ranked Candidates
```

The retrieval engine should depend on the interface, not the implementation.

---

# 28. Context Engineering

## Philosophy

The platform is built around the belief that:

> **The quality of the context determines the quality of the answer.**

Prompt engineering alone cannot compensate for poor retrieval.

Context Engineering is therefore treated as a dedicated subsystem.

---

## Responsibilities

The Context Engineering layer is responsible for:

* Selecting final chunks
* Removing duplicate information
* Preserving document ordering
* Trimming unnecessary content
* Respecting context limits
* Attaching citations
* Preparing structured context for the LLM

It should not perform retrieval.

---

## Context Assembly Pipeline

```text
Retrieved Chunks

↓

Re-ranked Chunks

↓

Duplicate Removal

↓

Parent Expansion (optional)

↓

Context Compression (optional)

↓

Citation Generation

↓

Prompt Builder
```

---

## Context Size

The platform should avoid sending excessive information to the LLM.

Instead, it should prioritize:

* Highly relevant evidence
* Minimal redundancy
* Clear citations
* Logical ordering

More context does not necessarily produce better answers.

---

## Context Ordering

When assembling the prompt:

1. Highest-ranked evidence first.
2. Preserve logical document flow where possible.
3. Keep chunks from the same document together when beneficial.
4. Maintain citation references.

---

# 29. Prompt Construction Framework

## Philosophy

Prompt construction is deterministic.

The prompt builder should not make retrieval decisions.

Its only responsibility is assembling the final prompt from the selected context.

---

## Prompt Template

The system prompt should include:

* Assistant role
* Response guidelines
* Citation requirements
* Hallucination policy

The user prompt should include:

* Original user question

The context section should include:

* Retrieved evidence
* Metadata references
* Source identifiers

---

## Hallucination Policy

The model should be instructed to:

* Prefer retrieved evidence.
* State when information is unavailable.
* Avoid inventing facts.
* Cite supporting evidence whenever possible.

---

# 30. SQL Integration

## Purpose

Structured business information belongs in PostgreSQL.

Examples include:

* Employees
* Departments
* Revenue
* Financial reports
* Leave balances
* Organizational data

These datasets represent authoritative sources of truth.

---

## Source of Truth Principle

Whenever a user's question targets structured business information, SQL should be preferred over document retrieval.

Examples:

"What was Q2 revenue?"

↓

SQL

---

"What is Employee 12345's department?"

↓

SQL

---

"What is our leave policy?"

↓

Enterprise RAG

---

"What caused revenue to decrease?"

↓

SQL

*

Enterprise RAG

---

## SQL Tool

The agent should invoke SQL through a dedicated tool.

Responsibilities:

* Parameterized queries
* Read-only access (initially)
* Schema discovery
* Query validation

The LLM should never generate executable SQL without validation.

---

# 31. GraphRAG Architecture

## Purpose

GraphRAG is used when answers depend on relationships rather than isolated documents.

Examples:

* Reporting hierarchies
* Project ownership
* Technology dependencies
* Organizational structure

---

## Storage

Graph data is stored in:

* Neo4j Community Edition

> **Implementation note (1.2.1):** the graph starts empty; there is no hardcoded
> demo seed. With `GRAPH_EXTRACTION_ENABLED=true`, upload/reindex extracts
> ontology-constrained entities and relationships from document chunks, validated
> against verbatim evidence and written with document/chunk provenance in one
> transaction; document deletion removes its derived edges. See `docs/graphrag.md`
> for the ontology, lifecycle, demo evaluation, and limitations.

---

## Example Entities

* Employee
* Department
* Project
* Technology
* Database
* Manager

---

## Example Relationships

* REPORTS_TO
* WORKS_ON
* MANAGES
* USES
* BELONGS_TO
* DEPENDS_ON

---

## Graph Retrieval

The agent should invoke GraphRAG when relationship traversal is required.

> **Implementation note (1.2.2):** natural-language GraphRAG is ACL-scoped. The LLM
> plans a validated single-hop lookup (allowed relationship type(s), named entity,
> direction); the backend builds a fixed parameterised Cypher template that always
> applies `$role IN r.allowed_roles AND r.security_rank <= $max_rank` and `LIMIT 25`.
> Edges without ACL properties fail closed. Raw Cypher is Administrator-only in REST
> and MCP and remains regex-guarded. No aggregates or multi-hop traversal are
> supported; SQL result rows remain unscoped.

Example:

```text
Employee

↓

Manager

↓

Project

↓

Technology
```

Traditional document retrieval should not attempt to solve complex multi-hop relationship queries.

---

# 32. Agent Architecture

## Philosophy

The agent is responsible for orchestration rather than knowledge storage.

Its primary responsibility is determining how a user's request should be solved.

---

## Responsibilities

The agent should:

* Understand user intent
* Build a plan
* Select appropriate tools
* Execute tools
* Observe results
* Retry when appropriate
* Assemble the final response

---

## Agent Workflow

```text
User Query

↓

Planning

↓

Query Classification

↓

Tool Selection

↓

Tool Execution

↓

Observation

↓

Reflection (optional)

↓

Context Assembly

↓

LLM

↓

Response
```

---

## Supported Tools

Initial tools:

* Enterprise RAG
* SQL
* GraphRAG
* Calculator
* Filesystem

Future tools:

* Web Search
* Email
* Calendar
* GitHub
* Slack
* Jira

The agent should invoke only the minimum set of tools required for a request.

---

# 33. Model Context Protocol (MCP)

## Purpose

MCP provides a standardized interface between AI clients and external tools.

The platform should expose selected capabilities through MCP servers.

---

## Initial MCP Servers

* Enterprise RAG
* SQL
* GraphRAG
* Filesystem

Future servers may expose additional enterprise integrations.

---

## MCP Philosophy

The platform should communicate with tools through standardized interfaces rather than tool-specific integrations whenever practical.

This allows new tools to be introduced with minimal impact on the agent.

---

## MCP Benefits

* Loose coupling
* Tool discoverability
* Standardized interfaces
* Improved interoperability
* Easier maintenance

---

**End of Part 4**

The next section will complete the Software Architecture Document with:

* Security Architecture
* Authentication & Authorization
* Observability
* Logging
* Metrics
* AI Evaluation Framework
* Benchmarking Framework
* Docker Architecture
* Deployment Architecture
* Scalability Strategy
* Testing Strategy
* Future Roadmap
---

# 34. Security Architecture

## Philosophy

Security is a foundational architectural concern rather than an optional feature.

The platform should ensure that users can only retrieve information they are authorized to access.

Authorization decisions should occur before retrieval whenever practical.

---

## Authentication

Initial authentication:

* JWT Authentication

Future support:

* OAuth2
* OpenID Connect
* Enterprise SSO

---

## Authorization

Authorization should follow Role-Based Access Control (RBAC).

Initial roles:

* Administrator
* HR
* Finance
* Engineering
* Employee

Future support:

* Attribute-Based Access Control (ABAC)

---

## Metadata Security

Every document chunk should contain authorization metadata.

Example:

```json
{
  "department": "Finance",
  "allowed_roles": [
    "Finance",
    "Administrator"
  ],
  "security_level": "Confidential"
}
```

Security filtering should occur before retrieval results are returned.

Unauthorized chunks must never enter the LLM context window.

---

# 35. Observability

## Philosophy

Every important stage of the AI pipeline should be observable.

The goal is to answer questions such as:

* Why was this answer generated?
* Which documents were retrieved?
* Which chunks were discarded?
* Which tool was selected?
* How long did each stage take?

Observability should support debugging, optimization, and future production operations.

---

## Logging

Structured JSON logs should be generated for:

* Requests
* Authentication
* Tool execution
* Retrieval
* Re-ranking
* Prompt construction
* LLM calls
* Errors

Logs should include correlation IDs to trace a request across services.

---

## Metrics

The platform should expose metrics for:

### API

* Request count
* Error count
* Response time
* Active sessions

---

### Retrieval

* Retrieval latency
* Candidate count
* Re-ranking latency
* Final context size

---

### LLM

* Prompt tokens
* Completion tokens
* Estimated token cost
* Generation latency

---

### Infrastructure

* CPU usage
* Memory usage
* Container health
* Qdrant statistics
* PostgreSQL health
* Neo4j health

Metrics should be exportable to Prometheus.

---

## Distributed Tracing

Every request should produce an end-to-end trace.

Example:

```text
User Request

↓

Authentication

↓

Planning

↓

SQL

↓

Hybrid Search

↓

Re-ranking

↓

Prompt Construction

↓

LLM endpoint

↓

Response
```

Tracing enables bottleneck identification and simplifies debugging.

---

# 36. AI Evaluation Framework

## Philosophy

Changes to the retrieval pipeline should be validated through objective evaluation rather than intuition.

Every modification should answer:

> Did this improve the system?

---

## Evaluation Dataset

Each evaluation entry should contain:

* Question
* Expected supporting documents
* Expected answer
* Metadata filters (if applicable)

---

## Evaluation Categories

The platform should support evaluation for:

* Retrieval quality
* Response quality
* Latency
* Tool selection
* Context construction

---

## Retrieval Metrics

Track metrics such as:

* Recall@K
* Precision@K
* Mean Reciprocal Rank (MRR)
* nDCG

These metrics help measure the effectiveness of retrieval independently of the LLM.

---

## LLM Evaluation

Initial evaluation should focus on:

* Citation completeness
* Answer relevance
* Groundedness
* Hallucination detection (basic)

An optional LLM-as-a-Judge is available behind `EVAL_JUDGE_ENABLED` (off by default).
It shares the configured LLM endpoint and key, may use a different model id via
`EVAL_JUDGE_MODEL` (defaults to `LLM_MODEL`), is recorded alongside deterministic
metrics, and never replaces them.

---

# 37. Benchmarking Framework

The platform should support repeatable experiments.

Examples:

* Recursive vs Semantic Chunking
* Hybrid Search vs Vector Search
* BGE vs Alternative Embeddings
* Different Re-ranking Models
* Context Window Sizes
* Parent–Child Retrieval vs Standard Retrieval

Each benchmark should produce reproducible reports for comparison over time.

---

# 38. Docker Architecture

The platform is designed for Docker-first development.

Initial services include:

* frontend
* backend
* postgres
* qdrant
* neo4j
* embedding-service
* reranker-service

Future additions may include:

* prometheus
* grafana
* redis
* nginx
* object storage

All infrastructure should be orchestrated using Docker Compose for local development.

---

# 39. Deployment Architecture

The initial deployment target is a single developer workstation.

Future deployment targets include:

* Virtual Machines
* Kubernetes
* Cloud container platforms

Deployment concerns should remain separate from application logic.

---

# 40. Scalability Strategy

The platform should scale by separating responsibilities into independently deployable services.

Examples:

* Scale retrieval independently of the API.
* Scale embedding inference independently of the LLM.
* Scale databases according to workload.

The architecture should avoid unnecessary coupling between services.

---

# 41. Testing Strategy

Testing should occur at multiple levels.

## Unit Tests

Validate individual components.

Examples:

* Chunking
* Metadata extraction
* Prompt construction

---

## Integration Tests

Validate interactions between services.

Examples:

* Backend ↔ Qdrant
* Backend ↔ PostgreSQL
* Backend ↔ Neo4j

---

## End-to-End Tests

Validate complete user workflows.

Examples:

* Upload document → Ask question → Receive cited response.
* SQL query routing.
* GraphRAG retrieval.

---

## Regression Tests

Evaluation datasets should be executed after significant architectural changes to ensure retrieval quality does not regress.

---

# 42. Future Roadmap

Potential future enhancements include:

* Semantic Chunking
* Contextual Retrieval
* RAPTOR
* ColBERT
* Multi-modal Retrieval
* Image Retrieval
* Audio Transcription
* Web Search Integration
* Multi-agent Collaboration
* Human Feedback Loops
* Long-term Memory
* Personalization
* Multi-tenant Architecture

The architecture is intentionally designed so these features can be introduced with minimal changes to the existing system.

---

# 43. Conclusion

The Enterprise AI Platform is designed to demonstrate modern AI engineering practices through a modular, maintainable, and extensible architecture.

Rather than treating the language model as the entire application, the platform separates retrieval, orchestration, storage, reasoning, evaluation, and observability into specialized subsystems.

This architecture enables experimentation, objective benchmarking, and incremental evolution while maintaining a stable foundation.

The project serves both as a production-inspired enterprise AI assistant and as a practical platform for learning, implementing, and evaluating contemporary AI system design.

---

# Appendix A – Core Architectural Principles

Every implementation within the project should reinforce the following principles:

* Separation of Concerns
* Loose Coupling
* Single Responsibility
* Configuration over Code
* Source of Truth First
* Context Engineering over Prompt Engineering
* Benchmark Before Optimizing
* Observability by Default
* Security by Design
* Docker-first Infrastructure

These principles are intended to guide future development decisions even as technologies and implementation details evolve.
---
