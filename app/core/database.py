"""Database connection, shared by the whole project."""

from sqlalchemy import MetaData, create_engine
from sqlalchemy.orm import DeclarativeBase, sessionmaker

from app.core.config import settings

# The engine manages the connections to PostgreSQL.
# pool_pre_ping tests a connection before using it, in case the database restarted.
engine = create_engine(settings.database_url, pool_pre_ping=True)

# Creates sessions. A session is one conversation with the database.
SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)


class Base(DeclarativeBase):
    """Every table class will inherit from this."""

    # Gives every database rule a clear, predictable name.
    metadata = MetaData(
        naming_convention={
            "pk": "pk_%(table_name)s",
            "fk": "fk_%(table_name)s_%(column_0_N_name)s",
            "uq": "uq_%(table_name)s_%(column_0_N_name)s",
            "ck": "ck_%(table_name)s_%(constraint_name)s",
            "ix": "ix_%(table_name)s_%(column_0_N_name)s",
        }
    )


def get_db():
    """Give one request its own session, and close it afterwards."""
    with SessionLocal() as db:
        yield db