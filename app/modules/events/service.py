"""Business rules for events, ticket types and gate staff.

Every change follows the same four steps:
  1. lock the organization, then the event (always in this order, to avoid deadlocks);
  2. check that the caller may do this;
  3. check that the current state allows it;
  4. save the change and its audit entry together.
"""

import logging
import uuid
from collections.abc import Sequence
from typing import Any

from sqlalchemy.orm import Session

from app.core import clock
from app.core.database import SessionLocal, flush_or_raise
from app.core.errors import ConflictError, InvalidInputError, NotFoundError
from app.core.pagination import PageRequest, fetch_page
from app.modules.accounts.models import User
from app.modules.audit import service as audit
from app.modules.audit.service import AuditAction
from app.modules.events import repository
from app.modules.events.models import Event, EventStaff, EventStatus, TicketType
from app.modules.events.schemas import (
    DATE_ORDER_MESSAGE,
    CreateEventRequest,
    CreateTicketTypeRequest,
    UpdateEventRequest,
    UpdateTicketTypeRequest,
    dates_are_in_order,
)
from app.modules.organizations import repository as organizations_repository
from app.modules.organizations.models import Organization, OrganizationRole, OrganizationStatus
from app.modules.organizations.permissions import EVENT_TEAM, has_role, require_role

logger = logging.getLogger(__name__)

# Buyers chose the event because of these, so they are frozen after the first order.
FROZEN_AFTER_FIRST_ORDER = {"venue", "timezone", "starts_at", "ends_at"}
# Changing these while people are buying would be unfair to them.
FROZEN_AFTER_SALES_START = {"sales_start", "queue_enabled"}


# ---------------------------------------------------------------------------
# Reading events
# ---------------------------------------------------------------------------


def list_public_events(
    db: Session, page: PageRequest
) -> tuple[Sequence[tuple[Event, str]], str | None]:
    query = repository.public_events_query(clock.now())
    return fetch_page(db, query, page, Event.starts_at, Event.id)


def list_team_events(
    db: Session, user: User, organization_id: uuid.UUID, page: PageRequest
) -> tuple[Sequence[Event], str | None, Organization]:
    """All events of one organization, including drafts."""
    organization = require_role(db, user, organization_id, *EVENT_TEAM)
    query = repository.organization_events_query(organization_id)
    items, next_cursor = fetch_page(db, query, page, Event.starts_at, Event.id)
    return items, next_cursor, organization


def get_event(
    db: Session, user: User | None, event_id: uuid.UUID
) -> tuple[Event, Organization, bool]:
    """Return an event, its organizer, and whether the caller may see the team view."""
    event = db.get(Event, event_id)
    if event is None:
        raise NotFoundError("Event")

    organization = db.get_one(Organization, event.organization_id)
    is_public = (
        event.status != EventStatus.DRAFT and organization.status == OrganizationStatus.ACTIVE
    )
    if is_public:
        return event, organization, has_role(db, user, organization.id, *EVENT_TEAM)

    # A draft, or an event of a suspended organizer. Only the event team may see it.
    if user is None:
        raise NotFoundError("Event")
    require_role(db, user, organization.id, *EVENT_TEAM, what="Event")
    return event, organization, True


# ---------------------------------------------------------------------------
# Changing events
# ---------------------------------------------------------------------------


def create_event(
    db: Session, user: User, organization_id: uuid.UUID, body: CreateEventRequest
) -> tuple[Event, Organization]:
    """Save a private draft."""
    organization = require_role(db, user, organization_id, *EVENT_TEAM)
    event = Event(organization_id=organization_id, **body.model_dump())
    db.add(event)
    db.flush()
    _record_event_audit(db, AuditAction.EVENT_CREATED, user, event)
    db.commit()
    return event, organization


def update_event(
    db: Session, user: User, event_id: uuid.UUID, body: UpdateEventRequest
) -> tuple[Event, Organization]:
    event, organization = _lock_event_for_team(db, user, event_id)
    _refuse_if_finished(event)

    # Ignore fields that are sent with the value they already have.
    changes = {
        name: value for name, value in body.changes().items() if value != getattr(event, name)
    }
    if not changes:
        return event, organization

    _check_event_changes(db, event, changes)
    details = audit.describe_changes(event, changes)
    for name, value in changes.items():
        setattr(event, name, value)
    if not dates_are_in_order(event.sales_start, event.sales_end, event.starts_at, event.ends_at):
        raise InvalidInputError("INVALID_DATES", f"The {DATE_ORDER_MESSAGE}.")

    _record_event_audit(db, AuditAction.EVENT_UPDATED, user, event, details)
    db.commit()
    return event, organization


def _check_event_changes(db: Session, event: Event, changes: dict[str, Any]) -> None:
    """Refuse changes that would break a promise already made to buyers."""
    changed = set(changes)

    if event.have_sales_started:
        if frozen := changed & FROZEN_AFTER_SALES_START:
            raise ConflictError(
                "SALES_ALREADY_STARTED",
                "These fields cannot change after sales start.",
                details=sorted(frozen),
            )
        if changes.get("max_per_buyer", event.max_per_buyer) < event.max_per_buyer:
            raise ConflictError(
                "BUYER_LIMIT_CANNOT_DECREASE",
                "The buyer limit can only go up after sales start.",
            )

    # Checkout (step 4) also locks the event, so a first order cannot slip in between this
    # check and our commit.
    frozen = changed & FROZEN_AFTER_FIRST_ORDER
    if frozen and repository.has_any_order(db, event.id):
        raise ConflictError(
            "EVENT_HAS_ORDERS",
            "The venue and schedule cannot change after the first order.",
            details=sorted(frozen),
        )


def publish_event(db: Session, user: User, event_id: uuid.UUID) -> tuple[Event, Organization]:
    """Make a draft visible to everyone, if it is ready."""
    event, organization = _lock_event_for_team(db, user, event_id)
    if event.status != EventStatus.DRAFT:
        raise ConflictError("EVENT_NOT_DRAFT", "Only a draft can be published.")
    if organization.status != OrganizationStatus.ACTIVE:
        raise ConflictError(
            "ORGANIZATION_NOT_APPROVED", "A platform admin must approve the organization first."
        )

    # Collect every problem, so the organizer can fix them all at once. The dates and the
    # buyer limit were already checked when the draft was saved.
    problems = []
    if not repository.has_sellable_ticket_type(db, event.id):
        problems.append("Add at least one ticket type that is on sale.")
    if event.sales_end <= clock.now():
        problems.append("The sales end time has already passed.")
    if problems:
        raise ConflictError("EVENT_NOT_READY", "The event is not ready to publish.", problems)

    event.status = EventStatus.PUBLISHED
    _record_event_audit(db, AuditAction.EVENT_PUBLISHED, user, event)
    db.commit()
    return event, organization


def complete_finished_events() -> None:
    """Mark events as COMPLETED after they end. The scheduler starts this regularly."""
    with SessionLocal() as db:
        count = repository.complete_finished_events(db, clock.now())
        db.commit()
    if count:
        logger.info("Events completed", extra={"count": count})


# ---------------------------------------------------------------------------
# Ticket types
# ---------------------------------------------------------------------------


def list_ticket_types(
    db: Session, user: User | None, event_id: uuid.UUID, page: PageRequest
) -> tuple[Sequence[TicketType], str | None, bool]:
    """Ticket types follow the visibility of their event."""
    event, _, is_team = get_event(db, user, event_id)
    query = repository.ticket_types_query(event.id)
    items, next_cursor = fetch_page(db, query, page, TicketType.name, TicketType.id)
    return items, next_cursor, is_team


def create_ticket_type(
    db: Session, user: User, event_id: uuid.UUID, body: CreateTicketTypeRequest
) -> TicketType:
    event, _ = _lock_event_for_team(db, user, event_id)
    _refuse_if_finished(event)
    ticket_type = TicketType(event_id=event.id, **body.model_dump())
    db.add(ticket_type)
    flush_or_raise(db, {"uq_ticket_types_event_id_name": _name_taken()})
    audit.record(
        db,
        AuditAction.TICKET_TYPE_CREATED,
        entity_type="ticket_type",
        entity_id=ticket_type.id,
        actor_id=user.id,
        organization_id=event.organization_id,
        details=body.model_dump(),
    )
    db.commit()
    return ticket_type


def update_ticket_type(
    db: Session, user: User, ticket_type_id: uuid.UUID, body: UpdateTicketTypeRequest
) -> TicketType:
    """Change the name, price or capacity, or pause sales.

    A new price affects only future orders: each order line keeps the price it was sold at.
    """
    found = db.get(TicketType, ticket_type_id)
    if found is None:
        raise NotFoundError("Ticket type")
    event, _ = _lock_event_for_team(db, user, found.event_id, what="Ticket type")
    _refuse_if_finished(event)
    # Lock the stock too, so nobody can reserve tickets while we compare the numbers.
    ticket_type = repository.lock_ticket_type(db, ticket_type_id)

    changes = {
        name: value for name, value in body.changes().items() if value != getattr(ticket_type, name)
    }
    if not changes:
        return ticket_type

    in_use = ticket_type.reserved_qty + ticket_type.sold_qty
    if changes.get("total_qty", ticket_type.total_qty) < in_use:
        raise ConflictError(
            "CAPACITY_TOO_LOW",
            "The capacity cannot be lower than the tickets already held or sold.",
            details={"minimum": in_use},
        )

    details = audit.describe_changes(ticket_type, changes)
    for name, value in changes.items():
        setattr(ticket_type, name, value)
    flush_or_raise(db, {"uq_ticket_types_event_id_name": _name_taken()})
    audit.record(
        db,
        AuditAction.TICKET_TYPE_UPDATED,
        entity_type="ticket_type",
        entity_id=ticket_type.id,
        actor_id=user.id,
        organization_id=event.organization_id,
        details=details,
    )
    db.commit()
    return ticket_type


# ---------------------------------------------------------------------------
# Gate staff
# ---------------------------------------------------------------------------


def list_staff(
    db: Session, user: User, event_id: uuid.UUID, page: PageRequest
) -> tuple[Sequence[tuple[EventStaff, str]], str | None]:
    event = db.get(Event, event_id)
    if event is None:
        raise NotFoundError("Event")
    require_role(db, user, event.organization_id, *EVENT_TEAM, what="Event")
    query = repository.active_staff_query(event.id)
    return fetch_page(db, query, page, User.email_norm, EventStaff.id)


def assign_staff(
    db: Session, user: User, event_id: uuid.UUID, member_id: uuid.UUID
) -> tuple[EventStaff, str]:
    """Let a gate staff member of the same organization check tickets at this event."""
    event, _ = _lock_event_for_team(db, user, event_id)
    _refuse_if_finished(event)

    found = organizations_repository.find_active_member(db, event.organization_id, member_id)
    if found is None:
        raise NotFoundError("Member")
    member, member_user = found
    if member.role != OrganizationRole.GATE_STAFF:
        raise ConflictError("NOT_GATE_STAFF", "Only members with the GATE_STAFF role can do this.")

    assignment = repository.find_assignment(db, event.id, member.id)
    if assignment is None:
        assignment = EventStaff(
            event_id=event.id, member_id=member.id, organization_id=event.organization_id
        )
        db.add(assignment)
    elif assignment.revoked_at is None:
        raise ConflictError("ALREADY_ASSIGNED", "This person is already assigned to the event.")
    else:
        assignment.revoked_at = None
        assignment.assigned_at = clock.now()
    db.flush()
    _record_staff_audit(db, AuditAction.GATE_STAFF_ASSIGNED, user, assignment)
    db.commit()
    return assignment, member_user.email_norm


def revoke_staff(db: Session, user: User, event_id: uuid.UUID, member_id: uuid.UUID) -> None:
    """Stop someone from checking tickets at this event. Their earlier scans are kept."""
    event, _ = _lock_event_for_team(db, user, event_id)
    assignment = repository.find_assignment(db, event.id, member_id)
    if assignment is None or assignment.revoked_at:
        raise NotFoundError("Assignment")
    assignment.revoked_at = clock.now()
    _record_staff_audit(db, AuditAction.GATE_STAFF_REVOKED, user, assignment)
    db.commit()


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _lock_event_for_team(
    db: Session, user: User, event_id: uuid.UUID, what: str = "Event"
) -> tuple[Event, Organization]:
    """Lock the organization and the event, after checking that the user may manage it."""
    event = db.get(Event, event_id)
    if event is None:
        raise NotFoundError(what)
    organizations_repository.lock_organization(db, event.organization_id)
    organization = require_role(db, user, event.organization_id, *EVENT_TEAM, what=what)
    return repository.lock_event(db, event_id), organization


def _refuse_if_finished(event: Event) -> None:
    if event.is_finished:
        raise ConflictError("EVENT_FINISHED", "This event is over or cancelled.")


def _name_taken() -> ConflictError:
    return ConflictError(
        "TICKET_TYPE_NAME_TAKEN", "This event already has a ticket type with this name."
    )


def _record_event_audit(
    db: Session,
    action: AuditAction,
    user: User,
    event: Event,
    details: dict[str, Any] | None = None,
) -> None:
    audit.record(
        db,
        action,
        entity_type="event",
        entity_id=event.id,
        actor_id=user.id,
        organization_id=event.organization_id,
        details=details,
    )


def _record_staff_audit(
    db: Session, action: AuditAction, user: User, assignment: EventStaff
) -> None:
    audit.record(
        db,
        action,
        entity_type="event_staff",
        entity_id=assignment.id,
        actor_id=user.id,
        organization_id=assignment.organization_id,
        details={
            "event_id": str(assignment.event_id),
            "member_id": str(assignment.member_id),
        },
    )
