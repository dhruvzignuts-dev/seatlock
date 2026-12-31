"""Web addresses for events, ticket types and gate staff."""

import uuid

from fastapi import APIRouter, status

from app.core.database import DbSession
from app.core.pagination import Page, Paging
from app.modules.accounts.dependencies import OptionalUser, VerifiedUser
from app.modules.events import service
from app.modules.events.models import TicketType
from app.modules.events.schemas import (
    AssignStaffRequest,
    CreateEventRequest,
    CreateTicketTypeRequest,
    EventStaffResponse,
    PublicEventResponse,
    PublicTicketTypeResponse,
    TeamEventResponse,
    TeamTicketTypeResponse,
    UpdateEventRequest,
    UpdateTicketTypeRequest,
)

router = APIRouter()

# ---- Events ----


@router.get("/events", tags=["Events"])
def list_public_events(db: DbSession, page: Paging) -> Page[PublicEventResponse]:
    """Public. Published events that are not over, soonest first."""
    items, next_cursor = service.list_public_events(db, page)
    return Page(
        items=[PublicEventResponse.from_event(event, name) for event, name in items],
        next_cursor=next_cursor,
    )


@router.get("/organizations/{organization_id}/events", tags=["Events"])
def list_team_events(
    organization_id: uuid.UUID, current: VerifiedUser, db: DbSession, page: Paging
) -> Page[TeamEventResponse]:
    """Owner or manager. Includes drafts."""
    items, next_cursor, organization = service.list_team_events(
        db, current.user, organization_id, page
    )
    return Page(
        items=[TeamEventResponse.from_event(event, organization.name) for event in items],
        next_cursor=next_cursor,
    )


@router.post(
    "/organizations/{organization_id}/events",
    status_code=status.HTTP_201_CREATED,
    tags=["Events"],
)
def create_event(
    organization_id: uuid.UUID, body: CreateEventRequest, current: VerifiedUser, db: DbSession
) -> TeamEventResponse:
    """Owner or manager. Saves a private draft."""
    event, organization = service.create_event(db, current.user, organization_id, body)
    return TeamEventResponse.from_event(event, organization.name)


@router.get("/events/{event_id}", tags=["Events"])
def read_event(
    event_id: uuid.UUID, current: OptionalUser, db: DbSession
) -> TeamEventResponse | PublicEventResponse:
    """Public once published. Owners and managers also see drafts and internal fields."""
    user = current.user if current else None
    event, organization, is_team = service.get_event(db, user, event_id)
    response_type = TeamEventResponse if is_team else PublicEventResponse
    return response_type.from_event(event, organization.name)


@router.patch("/events/{event_id}", tags=["Events"])
def update_event(
    event_id: uuid.UUID, body: UpdateEventRequest, current: VerifiedUser, db: DbSession
) -> TeamEventResponse:
    """Owner or manager. Some fields are frozen after sales start or the first order."""
    event, organization = service.update_event(db, current.user, event_id, body)
    return TeamEventResponse.from_event(event, organization.name)


@router.post("/events/{event_id}/publish", tags=["Events"])
def publish_event(event_id: uuid.UUID, current: VerifiedUser, db: DbSession) -> TeamEventResponse:
    """Owner or manager. Needs an approved organization and a ticket type on sale."""
    event, organization = service.publish_event(db, current.user, event_id)
    return TeamEventResponse.from_event(event, organization.name)


# ---- Ticket types ----


@router.get("/events/{event_id}/ticket-types", tags=["Ticket types"])
def list_ticket_types(
    event_id: uuid.UUID, current: OptionalUser, db: DbSession, page: Paging
) -> Page[TeamTicketTypeResponse] | Page[PublicTicketTypeResponse]:
    """Public once the event is published. Owners and managers also see stock details."""
    user = current.user if current else None
    items, next_cursor, is_team = service.list_ticket_types(db, user, event_id, page)
    if is_team:
        team_items = [TeamTicketTypeResponse.model_validate(item) for item in items]
        return Page[TeamTicketTypeResponse](items=team_items, next_cursor=next_cursor)
    public_items = [PublicTicketTypeResponse.model_validate(item) for item in items]
    return Page[PublicTicketTypeResponse](items=public_items, next_cursor=next_cursor)


@router.post(
    "/events/{event_id}/ticket-types",
    status_code=status.HTTP_201_CREATED,
    response_model=TeamTicketTypeResponse,
    tags=["Ticket types"],
)
def create_ticket_type(
    event_id: uuid.UUID, body: CreateTicketTypeRequest, current: VerifiedUser, db: DbSession
) -> TicketType:
    """Owner or manager."""
    return service.create_ticket_type(db, current.user, event_id, body)


@router.patch(
    "/ticket-types/{ticket_type_id}",
    response_model=TeamTicketTypeResponse,
    tags=["Ticket types"],
)
def update_ticket_type(
    ticket_type_id: uuid.UUID, body: UpdateTicketTypeRequest, current: VerifiedUser, db: DbSession
) -> TicketType:
    """Owner or manager. Set status to PAUSED to stop sales of this type."""
    return service.update_ticket_type(db, current.user, ticket_type_id, body)


# ---- Gate staff ----


@router.get("/events/{event_id}/staff", tags=["Gate staff"])
def list_staff(
    event_id: uuid.UUID, current: VerifiedUser, db: DbSession, page: Paging
) -> Page[EventStaffResponse]:
    """Owner or manager."""
    items, next_cursor = service.list_staff(db, current.user, event_id, page)
    return Page(
        items=[
            EventStaffResponse(
                member_id=staff.member_id, email=email, assigned_at=staff.assigned_at
            )
            for staff, email in items
        ],
        next_cursor=next_cursor,
    )


@router.post("/events/{event_id}/staff", status_code=status.HTTP_201_CREATED, tags=["Gate staff"])
def assign_staff(
    event_id: uuid.UUID, body: AssignStaffRequest, current: VerifiedUser, db: DbSession
) -> EventStaffResponse:
    """Owner or manager. The member must have the GATE_STAFF role."""
    staff, email = service.assign_staff(db, current.user, event_id, body.member_id)
    return EventStaffResponse(member_id=staff.member_id, email=email, assigned_at=staff.assigned_at)


@router.delete(
    "/events/{event_id}/staff/{member_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    tags=["Gate staff"],
)
def revoke_staff(
    event_id: uuid.UUID, member_id: uuid.UUID, current: VerifiedUser, db: DbSession
) -> None:
    """Owner or manager."""
    service.revoke_staff(db, current.user, event_id, member_id)
