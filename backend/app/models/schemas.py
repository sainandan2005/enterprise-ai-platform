"""Domain schemas shared across the platform."""
from datetime import datetime, timezone
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator

# ---------------------------------------------------------------------------
# Standard response envelope (API spec section 3)
# ---------------------------------------------------------------------------


class ApiError(BaseModel):
    code: str
    message: str


class ApiResponse(BaseModel):
    success: bool
    data: Any | None = None
    message: str | None = None


class ErrorResponse(BaseModel):
    success: bool = False
    error: ApiError


# ---------------------------------------------------------------------------
# Auth
# ---------------------------------------------------------------------------

ROLES = ["Administrator", "HR", "Finance", "Engineering", "Employee"]


class LoginRequest(BaseModel):
    email: str
    password: str


class TokenPair(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"


class RefreshRequest(BaseModel):
    refresh_token: str


class UserProfile(BaseModel):
    id: str
    email: str
    full_name: str
    role: str
    department: str
    country: str


class UserCreate(BaseModel):
    email: str
    password: str = Field(min_length=8, description="Minimum 8 characters")
    full_name: str
    role: str
    department: str = "Engineering"
    country: str = "US"

    @field_validator("role")
    @classmethod
    def _valid_role(cls, v: str) -> str:
        if v not in ROLES:
            raise ValueError(f"role must be one of: {', '.join(ROLES)}")
        return v


class UserUpdate(BaseModel):
    role: str | None = None
    department: str | None = None
    country: str | None = None
    is_active: bool | None = None

    @field_validator("role")
    @classmethod
    def _valid_role(cls, v: str | None) -> str | None:
        if v is not None and v not in ROLES:
            raise ValueError(f"role must be one of: {', '.join(ROLES)}")
        return v


class PasswordReset(BaseModel):
    new_password: str = Field(min_length=8, description="Minimum 8 characters")


# ---------------------------------------------------------------------------
# Documents & chunks
# ---------------------------------------------------------------------------


class ChunkMetadata(BaseModel):
    """Minimum metadata attached to every chunk (FR-008)."""

    document_id: str
    chunk_id: str
    parent_id: str | None = None
    title: str
    source: str
    section: str | None = None
    page: int | None = None
    department: str = "Engineering"
    country: str = "US"
    language: str = "en"
    security_level: str = "Internal"
    allowed_roles: list[str] = Field(default_factory=lambda: ["Administrator"])
    version: str = "1.0"
    tags: list[str] = Field(default_factory=list)
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class Chunk(BaseModel):
    text: str
    metadata: ChunkMetadata


class DocumentOut(BaseModel):
    id: str
    title: str
    source: str
    filename: str = ""  # alias for source; frontend reads this field
    file_type: str
    status: str
    size_bytes: int = 0
    chunk_count: int
    department: str
    country: str
    security_level: str
    allowed_roles: list[str]
    version: str
    created_at: datetime
    updated_at: datetime


# ---------------------------------------------------------------------------
# Retrieval
# ---------------------------------------------------------------------------


class Citation(BaseModel):
    document_id: str
    chunk_id: str
    title: str
    source: str
    section: str | None = None
    page: int | None = None
    excerpt: str = ""


class RetrievedChunk(BaseModel):
    text: str
    metadata: ChunkMetadata
    score: float = 0.0
    retrieval_source: str = "vector"  # vector | keyword | hybrid


class SearchRequest(BaseModel):
    query: str
    top_k: int | None = None
    strategy: str | None = None
    filters: dict[str, Any] = Field(default_factory=dict)


class SearchResult(BaseModel):
    request_id: str
    query: str
    chunks: list[RetrievedChunk]
    parent_ids: list[str] = Field(default_factory=list)
    pipeline_trace: dict[str, Any] = Field(default_factory=dict)


# ---------------------------------------------------------------------------
# Chat / agent
# ---------------------------------------------------------------------------

QueryCategory = Literal[
    "enterprise_documents",
    "structured_data",
    "relationship_query",
    "calculation",
    "multi_source",
    "general_conversation",
]


class ChatRequest(BaseModel):
    message: str
    conversation_id: str | None = None


class ChatResponse(BaseModel):
    answer: str
    citations: list[Citation] = Field(default_factory=list)
    conversation_id: str
    request_id: str
    tools_used: list[str] = Field(default_factory=list)
    classification: str


class ConversationSummary(BaseModel):
    id: str
    title: str
    created_at: datetime
    updated_at: datetime | None = None


class MessageOut(BaseModel):
    id: str
    role: str
    content: str
    citations: list[dict] | None = None
    created_at: datetime


# ---------------------------------------------------------------------------
# SQL / Graph
# ---------------------------------------------------------------------------


class SqlQueryRequest(BaseModel):
    question: str | None = None
    sql: str | None = None  # admin/internal direct execution


class SqlQueryResponse(BaseModel):
    sql: str
    columns: list[str]
    rows: list[list[Any]]


class GraphSearchRequest(BaseModel):
    query: str
    echo_cypher: str | None = None


# ---------------------------------------------------------------------------
# Evaluation
# ---------------------------------------------------------------------------


class EvaluationRequest(BaseModel):
    name: str = "benchmark"
    config_overrides: dict[str, Any] = Field(default_factory=dict)
    k: int = 8
