"""Background jobs, run by the worker and scheduler containers.

The worker does the jobs. The scheduler ("Celery Beat") is a clock that starts them.
Jobs here stay very short: they only call a service, where the real rules live.
"""

import uuid
from typing import Any

from celery.signals import setup_logging, task_prerun

import app.models  # noqa: F401 - makes every table known to SQLAlchemy
from app.core.config import get_settings
from app.core.logging import configure_logging, request_id_var
from app.core.queue import celery_app
from app.modules.events import service as events_service
from app.modules.jobs import outbox
from app.modules.jobs.handlers import HANDLERS


@setup_logging.connect
def use_our_logging(**_: Any) -> None:
    """Write worker logs in the same JSON format as the API."""
    configure_logging(get_settings().log_level)


@task_prerun.connect
def give_job_an_id(**_: Any) -> None:
    """Give each job run its own ID, like a request ID, for the logs and audit history."""
    request_id_var.set(f"job-{uuid.uuid4()}")


@celery_app.task(name=outbox.PROCESS_OUTBOX_TASK)
def process_outbox() -> None:
    outbox.process_due_tasks(HANDLERS)


@celery_app.task(name="seatlock.complete_finished_events")
def complete_finished_events() -> None:
    events_service.complete_finished_events()


celery_app.conf.beat_schedule = {
    # Catches tasks whose "wake up" message was lost, and tasks waiting for a retry.
    "process-outbox": {"task": outbox.PROCESS_OUTBOX_TASK, "schedule": 60},
    "complete-finished-events": {"task": "seatlock.complete_finished_events", "schedule": 300},
}

# Celery looks for a variable with this name.
app = celery_app
