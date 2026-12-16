"""Application configuration. All values come from environment variables (FR-045, NFR-007)."""
from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict

DEFAULT_LLM_BASE_URL = "https://api.groq.com/openai/v1"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=(".env", "../.env"), env_file_encoding="utf-8", extra="ignore")

    # Application (FR-045: secrets not hardcoded — no production-usable defaults)
    app_name: str = "Enterprise AI Platform"
    app_env: str = "development"
    secret_key: str = ""
    algorithm: str = "HS256"
    access_token_expire_minutes: int = 60
    refresh_token_expire_days: int = 7

    # API
    api_v1_prefix: str = "/api/v1"
    backend_host: str = "0.0.0.0"
    backend_port: int = 8000

    # LLM provider (OpenAI-compatible chat completions; Groq by default)
    groq_api_key: str = ""
    groq_model: str = "openai/gpt-oss-120b"  # llama-3.3-70b-versatile was deprecated by Groq (404s)
    # Set LLM_BASE_URL to route the same client through another OpenAI-compatible
    # provider. Keeping the key/model names below avoids breaking existing
    # deployments and the evaluation baseline; their values are provider-neutral.
    llm_base_url: str = DEFAULT_LLM_BASE_URL

    # Databases
    database_url: str = "postgresql+asyncpg://eap:eap@localhost:5433/eap"
    qdrant_host: str = "localhost"
    qdrant_port: int = 6333
    qdrant_collection: str = "enterprise-documents"
    neo4j_uri: str = "bolt://localhost:7687"
    neo4j_user: str = "neo4j"
    # No usable code-level default; must come from environment (FR-045).
    neo4j_password: str = ""

    # AI services
    embedding_service_url: str = "http://localhost:8001"
    embedding_model_name: str = "BAAI/bge-small-en-v1.5"
    embedding_batch_size: int = 32
    reranker_service_url: str = "http://localhost:8002"
    reranker_model_name: str = "BAAI/bge-reranker-base"
    embedding_dimension: int = 384  # bge-small-en-v1.5

    # Chunking (FR-006, FR-007)
    chunk_size: int = 512
    chunk_overlap: int = 100
    chunking_strategy: str = "recursive"

    # Retrieval (FR-013..FR-016)
    retrieval_strategy: str = "hybrid"
    retrieval_top_n: int = 50
    retrieval_top_k: int = 8
    hybrid_semantic_weight: float = 0.7
    hybrid_keyword_weight: float = 0.3
    similarity_threshold: float = 0.0

    # Retrieval enhancement (FR-015) — each independently toggleable
    query_rewrite_enabled: bool = False
    query_expansion_enabled: bool = False
    multi_query_enabled: bool = False
    hyde_enabled: bool = False
    max_multi_queries: int = 3

    # Reranking (FR-017)
    reranker_enabled: bool = True

    # Context engineering (FR-018)
    max_context_tokens: int = 4000
    max_chunks_in_context: int = 8

    # Uploads (FR-004)
    max_upload_size_mb: int = 20
    upload_dir: str = "./data/uploads"

    # Evaluation (FR-038..FR-040 + 2026 practice)
    eval_judge_enabled: bool = False
    eval_judge_model: str = "openai/gpt-oss-20b"  # pinned; a judge upgrade is a test-set change

    # Observability
    otel_exporter_otlp_endpoint: str = "http://localhost:4318"
    prometheus_enabled: bool = True

    cors_origins: list[str] = [
        "http://localhost:3000", "http://127.0.0.1:3000",
    ]


@lru_cache
def get_settings() -> Settings:
    return Settings()
