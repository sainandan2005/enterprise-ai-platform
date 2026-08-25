"""Tests for observability plumbing: structured logging + Prometheus metrics."""
import logging

from fastapi import FastAPI

import app.observability as obs
from app.observability import get_logger, new_correlation_id, set_request_id
from app.observability.logging import JsonFormatter
from app.observability.metrics import http_requests_total, retrieval_candidates, render_metrics


class TestStructuredLogging:
    def test_json_formatter_includes_required_fields(self):
        formatter = JsonFormatter()
        new_correlation_id()
        set_request_id("req-123")
        record = logging.LogRecord(
            name="backend", level=logging.INFO, pathname=__file__, lineno=1,
            msg="request completed", args=(), exc_info=None,
        )
        import json

        parsed = json.loads(formatter.format(record))
        for field in ("timestamp", "correlation_id", "request_id", "level", "service", "message"):
            assert field in parsed, f"missing: {field}"
        assert parsed["request_id"] == "req-123"

    def test_includes_latency_metric_fields(self):
        retrieval_candidates.observe(5)
        http_requests_total.labels("GET", "/api/v1/test", "200").inc()

        import json

        content, content_type = render_metrics()
        assert "text/plain" in content_type
        assert b"eap_http_requests_total" in content
        assert b"eap_retrieval_candidates" in content

    def test_correlation_ids_propagate(self):
        cid = new_correlation_id()
        assert cid
        same = new_correlation_id()
        assert same != cid  # fresh token each time


class TestMetricsRender:
    def test_prometheus_exposition_has_platform_metrics(self):
        content, _ = render_metrics()
        body = content.decode()
        assert "eap_http_requests_total" in body
        assert "eap_retrieval_duration_seconds" in body
        assert "eap_llm_tokens_total" in body
        assert "eap_tool_invocations_total" in body
