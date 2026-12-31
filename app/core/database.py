"""Database connection and the helpers every model and service uses."""

from collections.abc import Iterator
from enum import StrEnum
from typing import Annotated

from fastapi import Depends
from sqlalchemy import CheckConstraint, MetaData, create_engine
from sqlalchemy.dialects.postgresql import TIMESTAMP
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.core.config import get_settings
from app.core.errors import AppError

engine = create_engine(
    get_settings().database_url,
    # Test a pooled connection before using it, so a database restart does not cause errors.
    pool_pre_ping=True,
    # Always receive times in UTC, whatever time zone the database server uses.
    connect_args={"options": "-c timezone=utc"},
)

# expire_on_commit=False lets us build the API response from an object after committing.
SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)


# "timestamptz" stores an exact moment, so it stays correct across time zones.
Timestamp = TIMESTAMP(timezone=True)


class Base(DeclarativeBase):
    """Parent class of every table.

    The naming convention gives every constraint a predictable name. We need the names
    to turn a database error into a helpful message (see `flush_or_raise`).
    """

    metadata = MetaData(
        naming_convention={
            "pk": "pk_%(table_name)s",
            "fk": "fk_%(table_name)s_%(column_0_N_name)s",
            "uq": "uq_%(table_name)s_%(column_0_N_name)s",
            "ck": "ck_%(table_name)s_%(constraint_name)s",
            "ix": "ix_%(table_name)s_%(column_0_N_name)s",
        }
    )


def allowed_values(column: str, values: type[StrEnum]) -> CheckConstraint:
    """Make the database reject any text that is not one of the enum's values."""
    options = ", ".join(f"'{value}'" for value in values)
    return CheckConstraint(f"{column} IN ({options})", name=f"{column}_allowed")


def get_db() -> Iterator[Session]:
    """Give one request its own database session.

    Services call `db.commit()` when their work is complete. If an error happens first,
    closing the session rolls everything back, so half-finished work is never saved.
    """
    with SessionLocal() as db:
        yield db


# Routes write `db: DbSession` to receive a session.
DbSession = Annotated[Session, Depends(get_db)]


def flush_or_raise(db: Session, errors_by_constraint: dict[str, AppError]) -> None:
    """Send pending changes to the database and translate a broken rule into our own error.

    Checking "does this name exist?" before inserting is not enough: two requests can both
    see "no" at the same moment. The database constraint is the real protection, so we let
    it decide and only translate its answer.
    """
    try:
        db.flush()
    except IntegrityError as error:
        db.rollback()
        constraint = getattr(getattr(error.orig, "diag", None), "constraint_name", None)
        if constraint in errors_by_constraint:
            raise errors_by_constraint[constraint] from error
        raise
