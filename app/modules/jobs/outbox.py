"""The outbox: a to-do list of background tasks, stored in PostgreSQL.

Why not simply send the email from the API? Because one of these could happen:
  * the email is sent, but saving the account fails; or
  * the account is saved, but the server crashes before the email is sent.

So we save the task in the SAME transaction as the change that needs it. Either both are
saved or neither is. A worker then does the task, and tries again if it fails.

A task can run twice, for example if the worker crashes after sending but before marking it
done. Every handler must therefore be safe to run again.
"""

import logging
import uuid
from collections.abc import Callable
from datetime import timedelta
from enum import StrEnum
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.core import clock
from app.core.database import SessionLocal
from app.core.queue import celery_app
from app.modules.jobs.models import OutboxEvent

logger = logging.getLogger(__name__)

# While a worker is busy with a task, other workers leave it alone for this long. If the
# worker crashes, the task becomes available again afterwards.
LEASE = timedelta(minutes=2)

# Wait longer after each failure, so a broken mail server is not flooded with requests.
RETRY_DELAYS = [timedelta(seconds=30), timedelta(minutes=2), timedelta(minutes=10)]
LONGEST_RETRY_DELAY = timedelta(hours=1)

PROCESS_OUTBOX_TASK = "seatlock.process_outbox"


class Topic(StrEnum):
    """The kinds of task we have. Each one needs a handler in app/modules/jobs/handlers.py."""

    SEND_VERIFICATION_EMAIL = "SEND_VERIFICATION_EMAIL"
    SEND_PASSWORD_RESET_EMAIL = "SEND_PASSWORD_RESET_EMAIL"  # noqa: S105 - a label
    SEND_INVITATION_EMAIL = "SEND_INVITATION_EMAIL"


# A handler receives the ID of the record that the task is about.
Handler = Callable[[uuid.UUID], None]


def add_task(
    db: Session,
    topic: Topic,
    aggregate_id: uuid.UUID,
    dedupe_key: str,
    payload: dict[str, Any] | None = None,
) -> None:
    """Add a task to the caller's transaction. Does nothing if the dedupe key exists.

    Never put a secret, such as an emailed token, in `payload`. It is stored as plain text.
    """
    db.execute(
        insert(OutboxEvent)
        .values(
            topic=topic, aggregate_id=aggregate_id, dedupe_key=dedupe_key, payload=payload or {}
        )
        .on_conflict_do_nothing(index_elements=["dedupe_key"])
    )


def add_email_task(db: Session, topic: Topic, aggregate_id: uuid.UUID) -> None:
    """Add an email task, but at most one per minute for the same person and email type.

    The current minute is part of the dedupe key. Pressing "forgot password" twenty times
    in a minute therefore sends one email, not twenty.
    """
    minute = clock.now().strftime("%Y-%m-%dT%H:%M")
    add_task(db, topic, aggregate_id, dedupe_key=f"{topic}:{aggregate_id}:{minute}")


def wake_worker() -> None:
    """Ask a worker to look at the outbox now. Call this only AFTER committing.

    This is only for speed. If Redis is down the request still succeeds, because the
    scheduler checks the outbox every minute anyway.
    """
    try:
        celery_app.send_task(PROCESS_OUTBOX_TASK, retry=False)
    except Exception as error:  # a failed nudge must never fail the request
        logger.warning("Could not wake the worker", extra={"error_type": type(error).__name__})


def process_due_tasks(handlers: dict[str, Handler], limit: int = 100) -> int:
    """Do the tasks that are due. Returns how many were attempted."""
    attempted = 0
    while attempted < limit:
        task = _claim_next_task()
        if task is None:
            break
        attempted += 1
        try:
            handlers[task.topic](task.aggregate_id)
        except Exception as error:  # one bad task must not stop the others
            _schedule_retry(task, error)
        else:
            _mark_done(task)
    return attempted


def _claim_next_task() -> OutboxEvent | None:
    """Take one due task and reserve it by moving its next due time forward."""
    with SessionLocal() as db:
        task = db.scalar(
            select(OutboxEvent)
            .where(OutboxEvent.done_at.is_(None), OutboxEvent.available_at <= clock.now())
            .order_by(OutboxEvent.available_at)
            .limit(1)
            # SKIP LOCKED lets several workers take different tasks without waiting.
            .with_for_update(skip_locked=True)
        )
        if task is None:
            return None
        task.attempts += 1
        task.available_at = clock.now() + LEASE
        # Commit now, so no row stays locked while we talk to the mail server.
        db.commit()
        return task


def _mark_done(task: OutboxEvent) -> None:
    with SessionLocal() as db:
        db.execute(
            update(OutboxEvent)
            .where(OutboxEvent.id == task.id)
            .values(done_at=clock.now(), last_error=None)
        )
        db.commit()


def _schedule_retry(task: OutboxEvent, error: Exception) -> None:
    has_short_delay = task.attempts <= len(RETRY_DELAYS)
    delay = RETRY_DELAYS[task.attempts - 1] if has_short_delay else LONGEST_RETRY_DELAY
    # Store only the kind of error. The full message could contain an email address.
    error_type = type(error).__name__
    with SessionLocal() as db:
        db.execute(
            update(OutboxEvent)
            .where(OutboxEvent.id == task.id)
            .values(available_at=clock.now() + delay, last_error=error_type)
        )
        db.commit()

    # An ERROR in the logs means the short retries did not help and a person should look.
    level = logging.WARNING if has_short_delay else logging.ERROR
    logger.log(
        level,
        "Background task failed and will be retried",
        extra={
            "topic": task.topic,
            "task_id": str(task.id),
            "attempts": task.attempts,
            "error_type": error_type,
        },
    )
