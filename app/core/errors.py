"""Every error the API returns has the same shape: code, message, details, request_id.

Services raise one of the classes below. They do not know about HTTP responses; the
handlers at the bottom of this file turn the error into JSON.
"""

import logging
from typing import Any

from fastapi import FastAPI, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from sqlalchemy.exc import OperationalError
from starlette.exceptions import HTTPException

logger = logging.getLogger(__name__)


class AppError(Exception):
    """An expected problem that the caller can understand and act on."""

    status_code = 400

    def __init__(self, code: str, message: str, details: Any = None) -> None:
        super().__init__(message)
        self.code = code  # Stable text for programs, such as "STOCK_UNAVAILABLE".
        self.message = message  # Plain sentence for people.
        self.details = details


class BadRequestError(AppError):
    """The request is readable but cannot be used, such as an expired emailed token."""

    status_code = 400


class UnauthorizedError(AppError):
    """We do not know who the caller is."""

    status_code = 401


class ForbiddenError(AppError):
    """We know who the caller is, and they are not allowed to do this."""

    status_code = 403


class NotFoundError(AppError):
    """The record does not exist, or the caller must not learn that it exists."""

    status_code = 404

    def __init__(self, what: str) -> None:
        super().__init__("NOT_FOUND", f"{what} not found.")


class ConflictError(AppError):
    """The request is valid but does not fit the current state, such as a duplicate name."""

    status_code = 409


class InvalidInputError(AppError):
    """A value breaks a business rule that simple type checking cannot see."""

    status_code = 422


class ErrorResponse(BaseModel):
    """The JSON body of every error. Shown in Swagger."""

    code: str
    message: str
    details: Any = None
    request_id: str


# Added to the application so Swagger documents the shared error format.
COMMON_ERROR_RESPONSES: dict[int | str, dict[str, Any]] = {
    "4XX": {"model": ErrorResponse, "description": "The request was refused"},
}


def _error_response(
    request: Request, status_code: int, code: str, message: str, details: Any = None
) -> JSONResponse:
    request_id = getattr(request.state, "request_id", "unknown")
    body = ErrorResponse(code=code, message=message, details=details, request_id=request_id)
    # The middleware normally adds this header, but it cannot do so for an unexpected crash.
    headers = {"X-Request-ID": request_id}
    if status_code == 401:
        headers["WWW-Authenticate"] = "Bearer"
    return JSONResponse(jsonable_encoder(body), status_code=status_code, headers=headers)


def register_error_handlers(app: FastAPI) -> None:
    """Connect each kind of error to the shared JSON format."""

    @app.exception_handler(AppError)
    async def handle_app_error(request: Request, error: AppError) -> JSONResponse:
        return _error_response(request, error.status_code, error.code, error.message, error.details)

    @app.exception_handler(RequestValidationError)
    async def handle_invalid_input(request: Request, error: RequestValidationError) -> JSONResponse:
        # Copy only the place and the reason. The original error also contains the submitted
        # value, which could be a password.
        details = [
            {"field": ".".join(str(part) for part in item["loc"]), "problem": item["msg"]}
            for item in error.errors()
        ]
        return _error_response(
            request, 422, "INVALID_INPUT", "Some values are missing or not valid.", details
        )

    @app.exception_handler(HTTPException)
    async def handle_http_error(request: Request, error: HTTPException) -> JSONResponse:
        # Raised by the framework itself, for example when the URL does not exist.
        code = {404: "NOT_FOUND", 405: "METHOD_NOT_ALLOWED"}.get(error.status_code, "HTTP_ERROR")
        return _error_response(request, error.status_code, code, str(error.detail))

    @app.exception_handler(OperationalError)
    async def handle_database_down(request: Request, error: OperationalError) -> JSONResponse:
        logger.error("Database unavailable", extra={"error_type": type(error.orig).__name__})
        return _error_response(
            request, 503, "SERVICE_UNAVAILABLE", "The service is busy. Please try again shortly."
        )

    @app.exception_handler(Exception)
    async def handle_unexpected_error(request: Request, error: Exception) -> JSONResponse:
        # The full details go to our logs. The caller only gets a request ID to report.
        logger.error("Unexpected error", exc_info=error)
        return _error_response(
            request, 500, "INTERNAL_ERROR", "Something went wrong. Please report the request ID."
        )
