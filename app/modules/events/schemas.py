"""Request and response bodies for events, ticket types and gate staff.

Public and team responses are separate classes. A public page can then never show an
internal field by accident, because its class does not contain that field.
"""

import uuid
from datetime import UTC, datetime
from typing import Annotated, Self
from zoneinfo import available_timezones

from pydantic import AfterValidator, AwareDatetime, ConfigDict, Field, model_validator

from app.core.schemas import PatchBody, RequestBody, ResponseBody, ShortText
from app.modules.events.models import Event, EventStatus, TicketTypeStatus

CURRENCY = "INR"
VALID_TIMEZONES = available_timezones()


def _check_timezone(value: str) -> str:
    if value not in VALID_TIMEZONES:
        raise ValueError("must be a time zone name such as Asia/Kolkata")
    return value


def _to_utc(value: datetime) -> datetime:
    if not 2000 <= value.year <= 2100:
        raise ValueError("must be between the years 2000 and 2100")
    return value.astimezone(UTC)


TimeZoneName = Annotated[ShortText, AfterValidator(_check_timezone)]

# AwareDatetime refuses a time without an offset. "19:00" alone could mean any country.
Moment = Annotated[AwareDatetime, AfterValidator(_to_utc)]

# strict=True refuses true, "5" and 5.0. The upper limits keep numbers inside the database type.
Quantity = Annotated[int, Field(strict=True, ge=1, le=1_000_000)]
BuyerLimit = Annotated[int, Field(strict=True, ge=1, le=100)]
PriceInPaise = Annotated[
    int, Field(strict=True, ge=0, le=1_000_000_000, description="Rs 500 is written as 50000")
]


# ---- Events: requests ----


class CreateEventRequest(RequestBody):
    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={
            "example": {
                "name": "Campus Live 2027",
                "venue": "Main Auditorium, Ahmedabad",
                "timezone": "Asia/Kolkata",
                "starts_at": "2027-03-20T19:00:00+05:30",
                "ends_at": "2027-03-20T23:00:00+05:30",
                "sales_start": "2027-02-01T10:00:00+05:30",
                "sales_end": "2027-03-20T18:00:00+05:30",
                "max_per_buyer": 4,
                "queue_enabled": False,
            }
        },
    )

    name: ShortText
    venue: ShortText
    timezone: TimeZoneName
    starts_at: Moment
    ends_at: Moment
    sales_start: Moment
    sales_end: Moment
    max_per_buyer: BuyerLimit
    queue_enabled: bool = False

    @model_validator(mode="after")
    def check_date_order(self) -> Self:
        if not dates_are_in_order(self.sales_start, self.sales_end, self.starts_at, self.ends_at):
            raise ValueError(DATE_ORDER_MESSAGE)
        return self


class UpdateEventRequest(PatchBody):
    """Send only the fields to change. The service checks the final dates together."""

    name: ShortText | None = None
    venue: ShortText | None = None
    timezone: TimeZoneName | None = None
    starts_at: Moment | None = None
    ends_at: Moment | None = None
    sales_start: Moment | None = None
    sales_end: Moment | None = None
    max_per_buyer: BuyerLimit | None = None
    queue_enabled: bool | None = None


DATE_ORDER_MESSAGE = (
    "dates must follow this order: sales start, sales end, event start, event end "
    "(sales may end exactly when the event starts)"
)


def dates_are_in_order(
    sales_start: datetime, sales_end: datetime, starts_at: datetime, ends_at: datetime
) -> bool:
    return sales_start < sales_end <= starts_at < ends_at


# ---- Events: responses ----


class PublicEventResponse(ResponseBody):
    """What everyone may see."""

    id: uuid.UUID
    name: str
    organizer_name: str
    venue: str
    timezone: str
    starts_at: datetime
    ends_at: datetime
    sales_start: datetime
    sales_end: datetime
    is_on_sale: bool
    max_per_buyer: int
    status: EventStatus

    @classmethod
    def from_event(cls, event: Event, organizer_name: str) -> Self:
        shared = {name: getattr(event, name) for name in cls.model_fields if hasattr(event, name)}
        return cls(**shared, organizer_name=organizer_name)


class TeamEventResponse(PublicEventResponse):
    """What owners and managers may see."""

    organization_id: uuid.UUID
    queue_enabled: bool
    cancelled_at: datetime | None


# ---- Ticket types ----


class CreateTicketTypeRequest(RequestBody):
    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={"example": {"name": "Standard", "price_minor": 50000, "total_qty": 400}},
    )

    name: ShortText
    price_minor: PriceInPaise
    total_qty: Quantity


class UpdateTicketTypeRequest(PatchBody):
    name: ShortText | None = None
    price_minor: PriceInPaise | None = None
    total_qty: Quantity | None = None
    status: TicketTypeStatus | None = None


class PublicTicketTypeResponse(ResponseBody):
    id: uuid.UUID
    event_id: uuid.UUID
    name: str
    status: TicketTypeStatus
    price_minor: int
    currency: str = CURRENCY
    available_qty: int


class TeamTicketTypeResponse(PublicTicketTypeResponse):
    total_qty: int
    reserved_qty: int
    sold_qty: int


# ---- Gate staff ----


class AssignStaffRequest(RequestBody):
    member_id: uuid.UUID


class EventStaffResponse(ResponseBody):
    member_id: uuid.UUID
    email: str
    assigned_at: datetime
