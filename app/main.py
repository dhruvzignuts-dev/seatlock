"""Creates the API."""

from typing import Annotated

from fastapi import Depends, FastAPI
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.database import get_db

app = FastAPI(title="SeatLock API")


@app.get("/api/v1/health")
def check_health(db: Annotated[Session, Depends(get_db)]):
    """Check that the API is running and can reach the database."""
    db.execute(text("SELECT 1"))
    return {"status": "ok"}