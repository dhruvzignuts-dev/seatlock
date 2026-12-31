"""Request IDs and structured logs.

Each request gets an ID. It is returned to the caller, written on every log line and saved
in the audit history, so one ID connects everything that happened during that request.
"""

import json
import logging
import re
import time
import uuid
from contextvars import ContextVar

from starlette.types import ASGIApp, Message, Receive, Scope, Send

# A ContextVar is like a global variable with a separate value for each request.
request_id_var: ContextVar[str] = ContextVar("request_id", default="system")

access_logger = logging.getLogger("seatlock.access")

# Accept an ID from the caller only if it is short and simple. Anything else could be used
# to write misleading text into our logs.
SAFE_REQUEST_ID = re.compile(r"[A-Za-z0-9_-]{8,64}")

# Only these extra values are written to the logs. A fixed list prevents someone from
# logging a password or token by accident.
ALLOWED_LOG_FIELDS = (
    "method",
    "path",
    "status",
    "duration_ms",
    "topic",
    "task_id",
    "attempts",
    "error_type",
    "count",
)


class JsonFormatter(logging.Formatter):
    """Write each log line as JSON, which log tools can search."""

    def format(self, record: logging.LogRecord) -> str:
        line = {
            "time": self.formatTime(record, "%Y-%m-%dT%H:%M:%S%z"),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
            "request_id": request_id_var.get(),
        }
        line |= {
            name: getattr(record, name) for name in ALLOWED_LOG_FIELDS if hasattr(record, name)
        }
        if record.exc_info:
            line["exception"] = self.formatException(record.exc_info)
        return json.dumps(line)


def configure_logging(level: str) -> None:
    """Send all logs to the console as JSON."""
    handler = logging.StreamHandler()
    handler.setFormatter(JsonFormatter())
    logging.basicConfig(level=level, handlers=[handler], force=True)


class RequestIdMiddleware:
    """Give each request an ID and log how it ended."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        sent_by_caller = dict(scope["headers"]).get(b"x-request-id", b"").decode("latin-1")
        request_id = (
            sent_by_caller if SAFE_REQUEST_ID.fullmatch(sent_by_caller) else str(uuid.uuid4())
        )
        request_id_var.set(request_id)
        scope.setdefault("state", {})["request_id"] = request_id

        started = time.perf_counter()
        status = 500  # Stays 500 if the application crashes before it answers.

        async def send_with_request_id(message: Message) -> None:
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
                headers = [h for h in message["headers"] if h[0].lower() != b"x-request-id"]
                message["headers"] = [*headers, (b"x-request-id", request_id.encode())]
            await send(message)

        try:
            await self.app(scope, receive, send_with_request_id)
        finally:
            access_logger.info(
                "Request finished",
                extra={
                    "method": scope["method"],
                    "path": scope["path"],  # Without the query string, which may be private.
                    "status": status,
                    "duration_ms": round((time.perf_counter() - started) * 1000, 1),
                },
            )
