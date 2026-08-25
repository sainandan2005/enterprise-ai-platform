# Coding Standards

**Project:** Enterprise AI Platform

**Version:** 1.0

---

# Purpose

This document defines the engineering standards used throughout the project.

Every contributor, whether human or AI coding agent, must follow these standards unless an explicit architectural decision requires otherwise.

The objectives are:

* Maintain consistency
* Improve readability
* Reduce technical debt
* Increase maintainability
* Encourage clean architecture
* Simplify code reviews

---

# Core Engineering Principles

Every implementation should reinforce the following principles:

* Single Responsibility Principle (SRP)
* Open/Closed Principle (OCP)
* Interface Segregation Principle (ISP)
* Dependency Inversion Principle (DIP)
* Separation of Concerns
* Composition over Inheritance
* Configuration over Code
* Explicit over Implicit

---

# General Rules

## Rule 1

Write code that is understandable before writing code that is clever.

Readability is preferred over unnecessary optimization.

---

## Rule 2

Avoid premature optimization.

Optimize only after measuring performance.

---

## Rule 3

Business logic must never depend directly on frameworks.

Frameworks are implementation details.

---

## Rule 4

Favor small, focused modules.

Large files should be split by responsibility.

---

## Rule 5

Avoid duplicate logic.

Shared functionality should be extracted into reusable components.

---

# Project Structure

Each module should own a single responsibility.

Example backend structure:

```text
backend/

api/
agents/
config/
database/
embeddings/
graph/
mcp/
models/
observability/
rag/
retrieval/
reranking/
security/
services/
tools/
utils/
```

Avoid placing unrelated functionality in the same module.

---

# Naming Conventions

## Python

Variables

```python
user_query
retrieved_chunks
```

Functions

```python
build_context()
generate_embeddings()
retrieve_documents()
```

Classes

```python
EmbeddingService
RetrievalPipeline
ChunkingStrategy
```

Constants

```python
MAX_CONTEXT_TOKENS
DEFAULT_CHUNK_SIZE
```

---

## TypeScript

Variables

```typescript
userQuery
retrievedChunks
```

Components

```typescript
ChatWindow
DocumentUploader
EvaluationDashboard
```

---

# File Size Guidelines

Recommended maximum sizes:

Python module

≈300 lines

TypeScript component

≈250 lines

If a file grows beyond these limits, consider refactoring.

These are guidelines rather than hard limits.

---

# Function Guidelines

Functions should:

* Perform one responsibility.
* Have descriptive names.
* Avoid excessive nesting.
* Minimize side effects.

Prefer:

```python
build_prompt()
```

instead of:

```python
process()
```

---

# Dependency Injection

Services should receive dependencies rather than creating them internally.

Preferred:

```python
RetrievalService(
    embedding_provider,
    reranker,
    vector_store
)
```

Avoid:

```python
RetrievalService()

↓

creates Qdrant

↓

creates reranker

↓

creates embedding model
```

This improves testing and flexibility.

---

# Configuration

Configuration should never be hardcoded.

Examples:

* Chunk size
* Overlap
* Embedding model
* LLM provider
* Retrieval strategy
* Context limits

All runtime configuration should originate from environment variables or configuration files.

---

# Error Handling

Every error should:

* Include meaningful context.
* Be logged.
* Return appropriate HTTP status codes.
* Avoid exposing sensitive information.

Do not suppress exceptions silently.

---

# Logging

Use structured JSON logging.

Every request should include:

* Timestamp
* Correlation ID
* Request ID
* Service Name
* Log Level
* Message

Important pipeline stages should generate logs.

Examples:

* Document uploaded
* Embedding generated
* Retrieval completed
* Reranking completed
* Prompt built
* LLM response received

---

# Testing

Every feature should include appropriate automated tests.

Preferred order:

1. Unit Tests
2. Integration Tests
3. End-to-End Tests

Bug fixes should include regression tests where practical.

---

# Documentation

Public classes and functions should include docstrings.

Complex algorithms should explain:

* Purpose
* Inputs
* Outputs
* Assumptions

Comments should explain *why*, not restate *what* the code already expresses.

---

# API Standards

REST endpoints should:

* Use nouns rather than verbs where appropriate.
* Return consistent response structures.
* Validate all input.
* Use standard HTTP status codes.

Example:

```text
POST /api/documents

GET /api/chat/history

GET /api/evaluation/results
```

---

# AI Engineering Standards

## Retrieval

The retrieval layer must not perform answer generation.

---

## Re-ranking

Re-ranking must not perform retrieval.

---

## Prompt Construction

Prompt construction must not perform retrieval decisions.

---

## LLM

The LLM must never be treated as the source of truth.

Its responsibility is reasoning over supplied context.

---

## Agent

The agent performs orchestration.

It should not directly contain retrieval logic.

---

# Security

Never:

* Hardcode secrets.
* Commit API keys.
* Log sensitive information.
* Expose internal stack traces to users.

Use environment variables for sensitive configuration.

---

# Docker

Every service should:

* Expose a health endpoint.
* Use deterministic startup.
* Shut down gracefully.

Services should communicate through Docker networking rather than localhost assumptions.

---

# Git Standards

Branch naming examples:

```text
feature/document-ingestion

feature/hybrid-search

feature/graphrag

fix/chunk-overlap

docs/update-sad
```

Commit messages should follow:

```text
feat: implement hybrid retrieval

fix: handle empty retrieval results

refactor: simplify retrieval pipeline

docs: update architecture document

test: add reranker integration tests
```

---

# Code Review Checklist

Before merging code, verify:

* Requirements are satisfied.
* Architecture is respected.
* Logging is included.
* Tests pass.
* Documentation is updated.
* Configuration is externalized.
* No secrets are committed.
* No unnecessary coupling has been introduced.

---

# Definition of Done

A task is complete only when:

* Implementation is finished.
* Tests pass.
* Logs are present where appropriate.
* Documentation is updated.
* Configuration is externalized.
* Code review issues are resolved.

Code that merely "works" is not considered complete.

The implementation must also satisfy the architectural, quality, and maintainability standards defined by this project.
