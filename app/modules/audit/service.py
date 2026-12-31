"""Write to the audit history."""

import uuid
from datetime import datetime
from enum import StrEnum
from typing import Any

from sqlalchemy.orm import Session

from app.core.logging import request_id_var
from app.modules.audit.models import AuditLog


class AuditAction(StrEnum):
    """Every action we record. One list keeps the names consistent."""

    EMAIL_VERIFIED = "EMAIL_VERIFIED"
    PASSWORD_RESET = "PASSWORD_RESET"  # noqa: S105 - a label, not a password
    REUSED_REFRESH_TOKEN = "REUSED_REFRESH_TOKEN"  # noqa: S105 - a label, not a token
    ORGANIZATION_CREATED = "ORGANIZATION_CREATED"
    ORGANIZATION_UPDATED = "ORGANIZATION_UPDATED"
    ORGANIZATION_STATUS_CHANGED = "ORGANIZATION_STATUS_CHANGED"
    MEMBER_INVITED = "MEMBER_INVITED"
    MEMBER_JOINED = "MEMBER_JOINED"
    MEMBER_ROLE_CHANGED = "MEMBER_ROLE_CHANGED"
    MEMBER_REMOVED = "MEMBER_REMOVED"
    EVENT_CREATED = "EVENT_CREATED"
    EVENT_UPDATED = "EVENT_UPDATED"
    EVENT_PUBLISHED = "EVENT_PUBLISHED"
    TICKET_TYPE_CREATED = "TICKET_TYPE_CREATED"
    TICKET_TYPE_UPDATED = "TICKET_TYPE_UPDATED"
    GATE_STAFF_ASSIGNED = "GATE_STAFF_ASSIGNED"
    GATE_STAFF_REVOKED = "GATE_STAFF_REVOKED"


def record(
    db: Session,
    action: AuditAction,
    *,
    entity_type: str,
    entity_id: uuid.UUID | None,
    actor_id: uuid.UUID | None,
    organization_id: uuid.UUID | None = None,
    details: dict[str, Any] | None = None,
) -> None:
    """Add an audit entry to the caller's transaction.

    This does not commit. The entry is saved together with the change it describes, so we
    never have a change without history, or history of a change that did not happen.

    Never put passwords, tokens, card data or QR codes in `details`.
    """
    db.add(
        AuditLog(
            actor_id=actor_id,
            organization_id=organization_id,
            action=action,
            entity_type=entity_type,
            entity_id=entity_id,
            request_id=request_id_var.get(),
            details=details or {},
        )
    )


def describe_changes(record_before: Any, changes: dict[str, Any]) -> dict[str, Any]:
    """Build audit details such as {"price_minor": {"from": 50000, "to": 60000}}.

    Call this before applying the changes, while the record still has its old values.
    """
    return {
        name: {"from": _to_json(getattr(record_before, name)), "to": _to_json(new_value)}
        for name, new_value in changes.items()
    }


def _to_json(value: Any) -> Any:
    return value.isoformat() if isinstance(value, datetime) else value
