"""Tells Alembic how to reach the database and which tables we expect."""

from alembic import context

from app.core.database import engine
from app.models import Base


def run_migrations() -> None:
    with engine.connect() as connection:
        context.configure(connection=connection, target_metadata=Base.metadata)
        # One transaction for everything: a failed migration leaves the database unchanged.
        with context.begin_transaction():
            context.run_migrations()


run_migrations()
