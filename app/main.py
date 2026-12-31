"""Creates the API. Uvicorn starts the `app` variable at the bottom of this file."""

from fastapi import APIRouter, FastAPI
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from sqlalchemy import text

import app.models  # noqa: F401 - makes every table known to SQLAlchemy
from app.core.config import get_settings
from app.core.database import DbSession
from app.core.errors import COMMON_ERROR_RESPONSES, register_error_handlers
from app.core.logging import RequestIdMiddleware, configure_logging
from app.modules.accounts.routes import router as accounts_router
from app.modules.events.routes import router as events_router
from app.modules.organizations.routes import admin_router
from app.modules.organizations.routes import router as organizations_router

API_PREFIX = "/api/v1"


class HealthResponse(BaseModel):
    status: str


health_router = APIRouter(tags=["Health"])


@health_router.get("/health")
def check_health(db: DbSession) -> HealthResponse:
    """Is the API running, and can it reach the database? Answers 503 if it cannot."""
    db.execute(text("SELECT 1"))
    return HealthResponse(status="ok")


def create_app() -> FastAPI:
    settings = get_settings()
    configure_logging(settings.log_level)

    api = FastAPI(
        title="SeatLock API",
        description="Sell event tickets without overselling, and check them at the gate.",
        version="0.3.0",
        docs_url=f"{API_PREFIX}/docs",
        redoc_url=None,
        openapi_url=f"{API_PREFIX}/openapi.json",
        responses=COMMON_ERROR_RESPONSES,
    )
    register_error_handlers(api)

    for router in (
        health_router,
        accounts_router,
        organizations_router,
        admin_router,
        events_router,
    ):
        api.include_router(router, prefix=API_PREFIX)

    if settings.cors_origins:
        # Only the listed websites may call the API from a browser.
        api.add_middleware(
            CORSMiddleware,
            allow_origins=settings.cors_origins,
            allow_methods=["GET", "POST", "PATCH", "DELETE"],
            allow_headers=["Authorization", "Content-Type", "X-Request-ID"],
            expose_headers=["X-Request-ID"],
        )
    # Added last, so it runs first and every other part can use the request ID.
    api.add_middleware(RequestIdMiddleware)
    return api


app = create_app()
