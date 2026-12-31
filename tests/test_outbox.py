"""Background tasks must survive failures and never run twice by accident."""

import smtplib
import uuid
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core import mailer
from app.modules.jobs import outbox
from app.modules.jobs.handlers import HANDLERS
from app.modules.jobs.models import OutboxEvent
from app.modules.jobs.outbox import Topic
from tests.conftest import FakeClock
from tests.world import PASSWORD, World


def test_every_topic_has_a_handler() -> None:
    assert set(HANDLERS) == set(Topic)


def test_failed_email_is_tried_again_later(
    client: TestClient, db: Session, fake_clock: FakeClock, monkeypatch: pytest.MonkeyPatch
) -> None:
    sent: list[str] = []

    def broken_server(to: str, subject: str, body: str) -> None:
        raise smtplib.SMTPServerDisconnected(f"could not send to {to}")

    monkeypatch.setattr(mailer, "send_email", broken_server)
    # The mail server is down, but signing up still works.
    body = {"email": "riya@example.com", "password": PASSWORD}
    assert client.post("/auth/signup", json=body).status_code == 201
    assert outbox.process_due_tasks(HANDLERS) == 1

    task = db.scalars(select(OutboxEvent)).one()
    assert (task.attempts, task.done_at) == (1, None)
    assert task.last_error == "SMTPServerDisconnected"  # No email address is stored.

    monkeypatch.setattr(mailer, "send_email", lambda to, subject, body: sent.append(to))
    assert outbox.process_due_tasks(HANDLERS) == 0  # It is not due yet.
    fake_clock.move_forward(seconds=31)
    assert outbox.process_due_tasks(HANDLERS) == 1
    assert sent == ["riya@example.com"]
    db.expire_all()
    assert db.scalars(select(OutboxEvent)).one().done_at is not None


def test_task_of_a_crashed_worker_becomes_available_again(
    db: Session, fake_clock: FakeClock
) -> None:
    outbox.add_task(db, Topic.SEND_INVITATION_EMAIL, uuid.uuid4(), dedupe_key="one")
    db.commit()
    assert outbox._claim_next_task() is not None  # A worker takes the task and then crashes.
    assert outbox._claim_next_task() is None
    fake_clock.move_forward(minutes=3)
    assert outbox._claim_next_task() is not None


def test_many_workers_do_each_task_once(db: Session) -> None:
    for number in range(20):
        outbox.add_task(db, Topic.SEND_INVITATION_EMAIL, uuid.uuid4(), dedupe_key=str(number))
    db.commit()
    done: list[uuid.UUID] = []
    handlers = {Topic.SEND_INVITATION_EMAIL: done.append}
    with ThreadPoolExecutor(4) as pool:
        list(pool.map(lambda _: outbox.process_due_tasks(handlers), range(4)))
    assert len(done) == len(set(done)) == 20


def test_repeated_requests_send_one_email_per_minute(
    client: TestClient, world: World, db: Session, fake_clock: FakeClock
) -> None:
    person = world.person("riya")
    fake_clock.set(person.user.created_at.replace(second=5))
    for _ in range(5):
        client.post("/auth/forgot-password", json={"email": "riya@example.com"})
    assert len(db.scalars(select(OutboxEvent)).all()) == 1


def test_request_succeeds_when_redis_is_down(monkeypatch: pytest.MonkeyPatch) -> None:
    def no_redis(*args: object, **kwargs: object) -> None:
        raise ConnectionError

    monkeypatch.undo()  # Use the real wake_worker again.
    monkeypatch.setattr(outbox.celery_app, "send_task", no_redis)
    outbox.wake_worker()  # Must not raise an error.
