"""FastAPI application entrypoint (SAD section 8.2).

Owns HTTP endpoints, security, validation, and routing — no AI logic here.
"""
import json
import logging
import time
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api import admin, auth, chat, documents, evaluation, graph, retrieval, sql_routes, verify
from app.api.admin import RECENT_LOGS
from app.config import get_settings
from app.observability import get_logger, new_correlation_id, set_request_id
from app.observability.logging import JsonFormatter, correlation_id_ctx
from app.observability.metrics import http_request_latency, http_requests_total
from app.observability.tracing import setup_tracing
from app.services import Container
from app.utils.errors import PlatformError

settings = get_settings()
logger = get_logger()


class LogTap(logging.Handler):
    """Mirror structured log lines into the admin ring buffer (FR-036 logs viewer)."""

    # Marker attribute (rather than an isinstance check) keeps attachment
    # idempotent even if this module is reloaded in-process.
    is_log_tap = True

    def emit(self, record: logging.LogRecord) -> None:
        try:
            formatted = self.format(record) if self.formatter else record.getMessage()
            RECENT_LOGS.append(json.loads(formatted))
        except Exception:
            pass


def _attach_log_tap() -> None:
    """Attach LogTap once to the application's structured logger.

    Every module logs through ``get_logger()`` (service="backend"), so a single
    handler on that logger mirrors those records into RECENT_LOGS for
    ``/api/v1/admin/logs``. Idempotent: re-imports/reloads do not duplicate
    entries. Exceptions in emit are swallowed so logging can never break a request.
    """
    backend_logger = logging.getLogger("backend")
    if any(getattr(handler, "is_log_tap", False) for handler in backend_logger.handlers):
        return
    tap = LogTap()
    tap.setFormatter(JsonFormatter())
    backend_logger.addHandler(tap)


_attach_log_tap()


@asynccontextmanager
async def lifespan(app: FastAPI):
    from app.database import init_db

    # Fail fast: auth is core; refuse to serve traffic with an unconfigured
    # signing secret instead of failing on the first login attempt (FR-045).
    if not settings.secret_key and settings.app_env != "development":
        raise RuntimeError(
            "SECRET_KEY is not configured. Set SECRET_KEY in the environment "
            "before starting the backend."
        )
    setup_tracing(app)
    await init_db()
    container = Container()
    try:
        await container.startup()
    except Exception as exc:  # infra may still be starting; health/readiness report it
        logger.error("startup dependency error", extra={"extra": {"error": str(exc)}})
    app.state.container = container
    logger.info("backend started")
    yield
    await container.shutdown()


app = FastAPI(
    title=settings.app_name,
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def observability_middleware(request: Request, call_next):
    request_id = request.headers.get("x-request-id") or new_correlation_id()
    set_request_id(request_id)
    # Reuse the client-visible request id as the correlation id so log lines
    # join 1:1 with HTTP responses (previously a fresh correlation id was
    # generated here, orphaning the structured logs from x-request-id).
    correlation_id_ctx.set(request_id)
    start = time.perf_counter()
    response = await call_next(request)
    latency = time.perf_counter() - start
    path = request.url.path
    http_requests_total.labels(request.method, path, str(response.status_code)).inc()
    http_request_latency.labels(path).observe(latency)
    RECENT_LOGS.append({
        "timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "correlation_id": request_id,
        "request_id": request_id,
        "level": "INFO",
        "service": "backend",
        "message": f"{request.method} {path} -> {response.status_code}",
        "latency_ms": int(latency * 1000),
    })
    response.headers["x-request-id"] = request_id
    return response


@app.exception_handler(PlatformError)
async def platform_error_handler(request: Request, exc: PlatformError):
    return JSONResponse(
        status_code=exc.status_code,
        content={"success": False, "error": {"code": exc.code, "message": exc.message}},
    )


@app.exception_handler(RequestValidationError)
async def validation_error_handler(request: Request, exc: RequestValidationError):
    return JSONResponse(
        status_code=422,
        content={"success": False, "error": {
            "code": "VALIDATION_ERROR",
            "message": "; ".join(
                f"{'.'.join(str(p) for p in e['loc'])}: {e['msg']}" for e in exc.errors()
            ),
        }},
    )


_STATUS_TO_CODE = {
    400: "VALIDATION_ERROR",
    401: "AUTHENTICATION_FAILED",
    403: "AUTHORIZATION_FAILED",
    404: "NOT_FOUND",
    405: "METHOD_NOT_ALLOWED",
    409: "CONFLICT",
    413: "PAYLOAD_TOO_LARGE",
    415: "UNSUPPORTED_MEDIA_TYPE",
    500: "INTERNAL_SERVER_ERROR",
}


@app.exception_handler(HTTPException)
async def http_exception_handler(request: Request, exc: HTTPException):
    """Map FastAPI/Starlette HTTPException into the platform envelope (API spec §3)."""
    detail = exc.detail
    code = None
    message = None
    if isinstance(detail, dict) and "code" in detail and "message" in detail:
        # preserve explicitly-structured detail payloads
        code = detail.get("code")
        message = detail.get("message")
    else:
        code = _STATUS_TO_CODE.get(exc.status_code, "INTERNAL_SERVER_ERROR")
        message = detail if isinstance(detail, str) else getattr(exc, "detail", None) or "Request failed."
    return JSONResponse(
        status_code=exc.status_code,
        content={"success": False, "error": {"code": code, "message": str(message)}},
    )


@app.exception_handler(Exception)
async def unhandled_error_handler(request: Request, exc: Exception):
    logger.error("unhandled error", extra={"extra": {"error": str(exc)}})
    return JSONResponse(
        status_code=500,
        content={"success": False, "error": {
            "code": "INTERNAL_SERVER_ERROR",
            "message": "An unexpected error occurred.",
        }},
    )


PREFIX = settings.api_v1_prefix
app.include_router(auth.router, prefix=PREFIX)
app.include_router(chat.router, prefix=PREFIX)
app.include_router(documents.router, prefix=PREFIX)
app.include_router(retrieval.router, prefix=PREFIX)
app.include_router(sql_routes.router, prefix=PREFIX)
app.include_router(graph.router, prefix=PREFIX)
app.include_router(evaluation.router, prefix=PREFIX)
app.include_router(admin.router, prefix=PREFIX)
app.include_router(verify.router, prefix=PREFIX)
