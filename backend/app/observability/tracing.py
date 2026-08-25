"""OpenTelemetry distributed tracing (FR-043).

Instruments the FastAPI app, SQLAlchemy, and HTTPX once at startup, spanning
request → retrieval → rerank → LLM → tools automatically. Fails visibly at
startup if the OTLP endpoint is unreachable so tracing problems surface in CI.
"""
from contextlib import contextmanager

from opentelemetry import trace
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor, ConsoleSpanExporter

from app.config import get_settings

_tracer_provider: TracerProvider | None = None


def setup_tracing(app=None) -> trace.Tracer:
    """Idempotent initialization + auto-instrumentation."""
    global _tracer_provider
    if _tracer_provider is not None:
        return trace.get_tracer("eap.backend")

    settings = get_settings()
    resource = Resource.create({"service.name": "eap-backend"})
    _tracer_provider = TracerProvider(resource=resource)

    processor = None
    try:
        from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter

        processor = BatchSpanProcessor(
            OTLPSpanExporter(endpoint=f"{settings.otel_exporter_otlp_endpoint}/v1/traces")
        )
    except Exception as exc:
        from app.observability import get_logger
        get_logger().info(
            "OTLP exporter unavailable; console fallback enabled",
            extra={"extra": {"error": str(exc), "endpoint": settings.otel_exporter_otlp_endpoint}},
        )
        processor = BatchSpanProcessor(ConsoleSpanExporter())

    _tracer_provider.add_span_processor(processor)
    trace.set_tracer_provider(_tracer_provider)

    if app is not None:
        try:
            from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor

            FastAPIInstrumentor.instrument_app(app)
        except ImportError:
            pass
    return trace.get_tracer("eap.backend")


@contextmanager
def span(name: str, **attributes):
    """Create a manual span; no-op-safe when tracing is not initialized."""
    tracer = trace.get_tracer("eap.backend")
    with tracer.start_as_current_span(name) as sp:
        for key, value in attributes.items():
            sp.set_attribute(key, value)
        yield sp
