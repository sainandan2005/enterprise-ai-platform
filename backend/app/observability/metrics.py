"""Prometheus metrics (FR-042) covering API, retrieval, LLM, and infrastructure."""
from prometheus_client import CONTENT_TYPE_LATEST, Counter, Gauge, Histogram, generate_latest

http_requests_total = Counter(
    "eap_http_requests_total", "HTTP requests", ["method", "path", "status"]
)
http_request_latency = Histogram(
    "eap_http_request_duration_seconds", "HTTP request latency", ["path"]
)
active_sessions = Gauge("eap_active_sessions", "Active chat sessions")

retrieval_latency = Histogram("eap_retrieval_duration_seconds", "Retrieval latency")
retrieval_candidates = Histogram("eap_retrieval_candidates", "Candidate count")
reranking_latency = Histogram("eap_reranking_duration_seconds", "Reranking latency")
final_context_chunks = Histogram("eap_context_chunks", "Final context chunk count")

llm_tokens = Counter("eap_llm_tokens_total", "LLM tokens", ["kind"])
llm_latency = Histogram("eap_llm_duration_seconds", "LLM generation latency")

tool_invocations = Counter("eap_tool_invocations_total", "Tool invocations", ["tool"])
ingested_documents = Counter("eap_ingested_documents_total", "Documents ingested", ["status"])


def render_metrics() -> tuple[bytes, str]:
    return generate_latest(), CONTENT_TYPE_LATEST
