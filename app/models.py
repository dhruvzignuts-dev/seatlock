"""Imports every table in one place, so Alembic can find them."""

from app.core.database import Base
from app.modules.accounts.models import User

__all__ = ["Base", "User"]