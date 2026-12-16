"""OpenTelemetry distributed tracing (FR-043).

Provides a tracer provider, an OTLP HTTP exporter, and the manual ``span()``
helper used by retrieval and agent code.

Auto-instrumentation is optional: the backend requirements only include
``opentelemetry-sdk`` and the OTLP HTTP exporter, not the FastAPI/SQLAlchemy/
HTTPX instrumentation packages. ``setup_tracing(app)`` enables FastAPI request
spans when ``opentelemetry-instrumentation-fastapi`` is installed and otherwise
logs that only manual spans are being recorded.

OTLP export is asynchronous (``BatchSpanProcessor``); starting the app with an
unreachable collector does not raise — the exporter retries in the background
and drops spans when its queue is full.
"""
from contextlib import contextmanager

from opentelemetry import trace
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor, ConsoleSpanExporter

from app.config import get_settings

_tracer_provider: TracerProvider | None = None
_instrumented_apps: set[int] = set()


def _log():
    from app.observability import get_logger

    return get_logger()


def _build_provider() -> TracerProvider:
    global _tracer_provider
    if _tracer_provider is not None:
        return _tracer_provider

    settings = get_settings()
    provider = TracerProvider(resource=Resource.create({"service.name": "eap-backend"}))
    try:
        from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter

        exporter = OTLPSpanExporter(
            endpoint=f"{settings.otel_exporter_otlp_endpoint}/v1/traces"
        )
    except Exception as exc:
        _log().warning(
            "OTLP exporter unavailable; console fallback enabled",
            extra={"extra": {"error": str(exc), "endpoint": settings.otel_exporter_otlp_endpoint}},
        )
        exporter = ConsoleSpanExporter()

    provider.add_span_processor(BatchSpanProcessor(exporter))
    trace.set_tracer_provider(provider)
    _tracer_provider = provider
    return provider


def _instrument_fastapi(app) -> None:
    """Enable FastAPI request spans when the optional instrumentor exists."""
    if app is None or id(app) in _instrumented_apps:
        return
    try:
        from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
    except ImportError:
        _log().warning(
            "FastAPI OpenTelemetry auto-instrumentation is not installed; "
            "only manual spans are recorded",
            extra={"extra": {"missing": "opentelemetry-instrumentation-fastapi"}},
        )
        _instrumented_apps.add(id(app))
        return
    try:
        FastAPIInstrumentor.instrument_app(app)
    except Exception as exc:
        _log().error(
            "FastAPI auto-instrumentation failed; manual spans still work",
            extra={"extra": {"error": str(exc)}},
        )
    _instrumented_apps.add(id(app))


def setup_tracing(app=None) -> trace.Tracer:
    """Idempotently initialize tracing and instrument ``app`` when supported."""
    _build_provider()
    _instrument_fastapi(app)
    return trace.get_tracer("eap.backend")


@contextmanager
def span(name: str, **attributes):
    """Create a manual span; no-op-safe when tracing is not initialized."""
    tracer = trace.get_tracer("eap.backend")
    with tracer.start_as_current_span(name) as sp:
        for key, value in attributes.items():
            sp.set_attribute(key, value)
        yield sp
