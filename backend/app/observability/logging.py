"""Structured JSON logging (FR-041) and request correlation."""
import json
import logging
import sys
import uuid
from contextvars import ContextVar
from datetime import datetime, timezone

correlation_id_ctx: ContextVar[str] = ContextVar("correlation_id", default="-")
request_id_ctx: ContextVar[str] = ContextVar("request_id", default="-")


def new_correlation_id() -> str:
    cid = str(uuid.uuid4())
    correlation_id_ctx.set(cid)
    return cid


def get_correlation_id() -> str:
    return correlation_id_ctx.get()


def set_request_id(request_id: str) -> None:
    request_id_ctx.set(request_id)


def get_request_id() -> str:
    return request_id_ctx.get()


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        log = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "correlation_id": correlation_id_ctx.get(),
            "request_id": request_id_ctx.get(),
            "level": record.levelname,
            "service": getattr(record, "service", "backend"),
            "message": record.getMessage(),
        }
        if record.exc_info:
            log["exception"] = self.formatException(record.exc_info)
        for key in ("stage", "latency_ms", "user_id", "tool", "document_id", "extra"):
            value = getattr(record, key, None)
            if value is not None:
                log[key] = value
        return json.dumps(log, default=str)


def get_logger(service: str = "backend") -> logging.Logger:
    logger = logging.getLogger(service)
    if not logger.handlers:
        handler = logging.StreamHandler(sys.stdout)
        handler.setFormatter(JsonFormatter())
        logger.addHandler(handler)
        logger.setLevel(logging.INFO)
        logger.propagate = False

    class _ServiceAdapter(logging.LoggerAdapter):
        def process(self, msg, kwargs):
            kwargs.setdefault("extra", {})
            kwargs["extra"]["service"] = service
            return msg, kwargs

    return _ServiceAdapter(logger, {})  # type: ignore[return-value]
