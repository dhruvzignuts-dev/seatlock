"""Database queries for events, ticket types and gate staff. No business rules here."""

import uuid
from datetime import datetime

from sqlalchemy import Select, exists, select, update
from sqlalchemy.orm import Session

from app.modules.accounts.models import User
from app.modules.events.models import (
    Event,
    EventStaff,
    EventStatus,
    TicketType,
    TicketTypeStatus,
)
from app.modules.orders.models import Order
from app.modules.organizations.models import (
    Organization,
    OrganizationMember,
    OrganizationStatus,
)

# ---- Events ----


def lock_event(db: Session, event_id: uuid.UUID) -> Event:
    return db.scalars(
        select(Event)
        .where(Event.id == event_id)
        .with_for_update(key_share=True)
        .execution_options(populate_existing=True)
    ).one()


def public_events_query(now: datetime) -> Select[tuple[Event, str]]:
    """Published events that are not over, each with its organizer's name."""
    return (
        select(Event, Organization.name)
        .join(Organization, Organization.id == Event.organization_id)
        .where(
            Event.status == EventStatus.PUBLISHED,
            Event.ends_at > now,
            # A suspended organizer's events disappear from the public list.
            Organization.status == OrganizationStatus.ACTIVE,
        )
    )


def organization_events_query(organization_id: uuid.UUID) -> Select[tuple[Event]]:
    return select(Event).where(Event.organization_id == organization_id)


def has_any_order(db: Session, event_id: uuid.UUID) -> bool:
    return bool(db.scalar(select(exists().where(Order.event_id == event_id))))


def complete_finished_events(db: Session, now: datetime) -> int:
    """Mark published events as COMPLETED once their end time has passed."""
    result = db.execute(
        update(Event)
        .where(Event.status == EventStatus.PUBLISHED, Event.ends_at <= now)
        .values(status=EventStatus.COMPLETED)
        .execution_options(synchronize_session=False)
    )
    return result.rowcount


# ---- Ticket types ----


def lock_ticket_type(db: Session, ticket_type_id: uuid.UUID) -> TicketType:
    return db.scalars(
        select(TicketType)
        .where(TicketType.id == ticket_type_id)
        .with_for_update(key_share=True)
        .execution_options(populate_existing=True)
    ).one()


def ticket_types_query(event_id: uuid.UUID) -> Select[tuple[TicketType]]:
    return select(TicketType).where(TicketType.event_id == event_id)


def has_sellable_ticket_type(db: Session, event_id: uuid.UUID) -> bool:
    query = exists().where(
        TicketType.event_id == event_id,
        TicketType.status == TicketTypeStatus.ON_SALE,
        TicketType.total_qty > 0,
    )
    return bool(db.scalar(select(query)))


# ---- Gate staff ----


def find_assignment(db: Session, event_id: uuid.UUID, member_id: uuid.UUID) -> EventStaff | None:
    """Also finds a revoked assignment, whose row is reused if the person is assigned again."""
    return db.scalar(
        select(EventStaff).where(EventStaff.event_id == event_id, EventStaff.member_id == member_id)
    )


def active_staff_query(event_id: uuid.UUID) -> Select[tuple[EventStaff, str]]:
    return (
        select(EventStaff, User.email_norm)
        .join(OrganizationMember, OrganizationMember.id == EventStaff.member_id)
        .join(User, User.id == OrganizationMember.user_id)
        .where(EventStaff.event_id == event_id, EventStaff.revoked_at.is_(None))
    )


def revoke_assignments_of_member(db: Session, member_id: uuid.UUID, now: datetime) -> None:
    db.execute(
        update(EventStaff)
        .where(EventStaff.member_id == member_id, EventStaff.revoked_at.is_(None))
        .values(revoked_at=now)
    )
