"""Shared test setup. Pytest loads this file automatically before any test.

The tests use a real PostgreSQL, because our most important rules live in the database. They
use their own database, "seatlock_test", and never touch your development data.
"""

import os
import re
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import datetime, timedelta

import psycopg
import pytest
from psycopg import sql
from sqlalchemy import make_url

from app.core.config import Settings

# ---- Choose the test database BEFORE importing anything that connects ----
development_url = make_url(Settings().database_url)
test_url = development_url.set(database="seatlock_test")
os.environ["DATABASE_URL"] = test_url.render_as_string(hide_password=False)
os.environ["ENVIRONMENT"] = "test"

from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import text  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

from app.core import clock, mailer  # noqa: E402
from app.core.database import Base, SessionLocal, engine  # noqa: E402
from app.main import app  # noqa: E402
from app.modules.jobs import outbox  # noqa: E402
from app.modules.jobs.handlers import HANDLERS  # noqa: E402
from tests.world import World  # noqa: E402


@pytest.fixture(scope="session", autouse=True)
def database() -> None:
    """Create a fresh test database once, using the real migrations."""
    assert engine.url.database == "seatlock_test", "Tests must never use another database"
    server_url = development_url.set(drivername="postgresql").render_as_string(hide_password=False)
    with psycopg.connect(server_url, autocommit=True) as connection:
        name = sql.Identifier("seatlock_test")
        connection.execute(sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(name))
        connection.execute(sql.SQL("CREATE DATABASE {}").format(name))
    command.upgrade(Config("alembic.ini"), "head")


@pytest.fixture(autouse=True)
def empty_tables(database: None) -> Iterator[None]:
    """Remove all rows after each test, so tests cannot affect each other."""
    yield
    tables = ", ".join(Base.metadata.tables)
    with engine.begin() as connection:
        connection.execute(text(f"TRUNCATE {tables}"))


@pytest.fixture(autouse=True)
def no_redis(monkeypatch: pytest.MonkeyPatch) -> None:
    """Tests run background tasks themselves, so they do not need Redis."""
    monkeypatch.setattr(outbox, "wake_worker", lambda: None)


@pytest.fixture
def client() -> Iterator[TestClient]:
    """Sends requests to the API without starting a server."""
    with TestClient(app, base_url="http://testserver/api/v1") as test_client:
        yield test_client


@pytest.fixture
def db() -> Iterator[Session]:
    """A database session for preparing data and checking results."""
    with SessionLocal() as session:
        yield session


@pytest.fixture
def world(client: TestClient, db: Session) -> World:
    """Short helpers for creating people, organizations and events. See tests/world.py."""
    return World(client, db)


class FakeClock:
    """Lets a test choose the current time."""

    def __init__(self) -> None:
        self.offset = timedelta(0)
        self.fixed: datetime | None = None
        self._real_now = clock.now

    def now(self) -> datetime:
        return self.fixed or self._real_now() + self.offset

    def move_forward(self, **duration: float) -> None:
        self.offset += timedelta(**duration)

    def set(self, moment: datetime) -> None:
        self.fixed = moment


@pytest.fixture
def fake_clock(monkeypatch: pytest.MonkeyPatch) -> FakeClock:
    fake = FakeClock()
    monkeypatch.setattr(clock, "now", fake.now)
    return fake


@dataclass
class Email:
    to: str
    subject: str
    body: str

    @property
    def token(self) -> str:
        """The secret token written in the email."""
        found = re.search(r"token is:\n\n(\S+)\n", self.body)
        assert found, "This email contains no token"
        return found.group(1)


@pytest.fixture
def mailbox(monkeypatch: pytest.MonkeyPatch) -> list[Email]:
    """Collects emails in a list instead of sending them."""
    emails: list[Email] = []
    monkeypatch.setattr(
        mailer, "send_email", lambda to, subject, body: emails.append(Email(to, subject, body))
    )
    return emails


@pytest.fixture
def run_worker(mailbox: list[Email]) -> Callable[[], int]:
    """Do all due background tasks now, as the worker would."""
    return lambda: outbox.process_due_tasks(HANDLERS)
