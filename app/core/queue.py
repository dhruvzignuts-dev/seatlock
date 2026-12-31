"""The Celery application, which carries background jobs through Redis.

The jobs themselves are defined in app/worker.py. This file only holds the connection, so
that any module can start a job without importing the worker.
"""

from celery import Celery

from app.core.config import get_settings

celery_app = Celery("seatlock", broker=get_settings().redis_url)
celery_app.conf.update(
    timezone="UTC",
    task_ignore_result=True,  # Results are stored in PostgreSQL, not in Redis.
    # Remove a job from Redis only after it finishes, so a worker crash does not lose it.
    task_acks_late=True,
    broker_connection_retry_on_startup=True,
    # If Redis is down, give up quickly instead of making the API caller wait.
    broker_transport_options={"socket_connect_timeout": 1},
)
