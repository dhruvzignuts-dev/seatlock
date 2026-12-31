"""The only place the application asks "what time is it?".

Every rule about expiry or sales windows calls `clock.now()`. Tests can then move
time forward by replacing this one function, instead of really waiting ten minutes.
"""

from datetime import UTC, datetime


def now() -> datetime:
    """Return the current time in UTC, with its time zone attached."""
    return datetime.now(UTC)
