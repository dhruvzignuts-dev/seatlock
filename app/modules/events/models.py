"""Tables for events, ticket types and gate staff."""

import uuid
from datetime import datetime
from enum import StrEnum

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core import clock
from app.core.database import Base, Timestamp, allowed_values


class EventStatus(StrEnum):
    DRAFT = "DRAFT"  # Only the team can see it.
    PUBLISHED = "PUBLISHED"
    COMPLETED = "COMPLETED"  # The end time has passed.
    CANCELLED = "CANCELLED"  # Final. Cancellation is built in step 7.


class TicketTypeStatus(StrEnum):
    ON_SALE = "ON_SALE"
    PAUSED = "PAUSED"


class Event(Base):
    """One event with its dates, sales window and buying rules."""

    __tablename__ = "events"
    __table_args__ = (
        UniqueConstraint("id", "organization_id"),  # Needed by event_staff.
        CheckConstraint(
            "sales_start < sales_end AND sales_end <= starts_at AND starts_at < ends_at",
            name="dates_in_order",
        ),
        CheckConstraint("max_per_buyer > 0", name="max_per_buyer_positive"),
        allowed_values("status", EventStatus),
        Index(None, "organization_id"),
        Index(None, "status", "starts_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    organization_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id"))
    name: Mapped[str] = mapped_column(Text)
    venue: Mapped[str] = mapped_column(Text)
    timezone: Mapped[str] = mapped_column(Text)
    starts_at: Mapped[datetime] = mapped_column(Timestamp)
    ends_at: Mapped[datetime] = mapped_column(Timestamp)
    sales_start: Mapped[datetime] = mapped_column(Timestamp)
    sales_end: Mapped[datetime] = mapped_column(Timestamp)
    max_per_buyer: Mapped[int] = mapped_column()
    queue_enabled: Mapped[bool] = mapped_column(default=False)
    status: Mapped[str] = mapped_column(Text, default=EventStatus.DRAFT)
    cancelled_at: Mapped[datetime | None] = mapped_column(Timestamp)

    @property
    def is_on_sale(self) -> bool:
        """True while tickets can be bought.

        The window is "half-open": the exact opening moment is included and the exact
        closing moment is not. There is then never a doubt about the boundary.
        """
        is_inside_window = self.sales_start <= clock.now() < self.sales_end
        return self.status == EventStatus.PUBLISHED and is_inside_window

    @property
    def have_sales_started(self) -> bool:
        """True from the first moment of sales, and stays true after sales end."""
        return self.status != EventStatus.DRAFT and clock.now() >= self.sales_start

    @property
    def is_finished(self) -> bool:
        """True when nothing about the event may change any more."""
        is_final = self.status in (EventStatus.COMPLETED, EventStatus.CANCELLED)
        # A published event can be over a few minutes before the worker marks it COMPLETED.
        return is_final or (self.status == EventStatus.PUBLISHED and clock.now() >= self.ends_at)


class TicketType(Base):
    """A price and a pool of stock, such as "Standard" or "VIP"."""

    __tablename__ = "ticket_types"
    __table_args__ = (
        UniqueConstraint("id", "event_id"),  # Needed by order_items.
        UniqueConstraint("event_id", "name"),
        # The most important rule in the project: stock can never be oversold, even if
        # the application code has a bug.
        CheckConstraint("reserved_qty + sold_qty <= total_qty", name="not_oversold"),
        CheckConstraint("reserved_qty >= 0 AND sold_qty >= 0", name="stock_not_negative"),
        CheckConstraint("price_minor >= 0", name="price_not_negative"),
        allowed_values("status", TicketTypeStatus),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    event_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("events.id"))
    name: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text, default=TicketTypeStatus.ON_SALE)
    # Money is a whole number of paise (Rs 500 = 50000). Decimals can round incorrectly.
    price_minor: Mapped[int] = mapped_column(BigInteger)
    total_qty: Mapped[int] = mapped_column()
    reserved_qty: Mapped[int] = mapped_column(default=0)
    sold_qty: Mapped[int] = mapped_column(default=0)

    @property
    def available_qty(self) -> int:
        return self.total_qty - self.reserved_qty - self.sold_qty


class EventStaff(Base):
    """Assigns a team member to work the gate at one event."""

    __tablename__ = "event_staff"
    __table_args__ = (
        UniqueConstraint("event_id", "member_id"),
        UniqueConstraint("id", "event_id"),  # Needed by check_ins.
        # Both links include organization_id. The database therefore refuses to assign a
        # member of one organization to another organization's event.
        ForeignKeyConstraint(
            ["event_id", "organization_id"], ["events.id", "events.organization_id"]
        ),
        ForeignKeyConstraint(
            ["member_id", "organization_id"],
            ["organization_members.id", "organization_members.organization_id"],
        ),
        Index(None, "member_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    event_id: Mapped[uuid.UUID] = mapped_column()
    member_id: Mapped[uuid.UUID] = mapped_column()
    organization_id: Mapped[uuid.UUID] = mapped_column()
    assigned_at: Mapped[datetime] = mapped_column(Timestamp, default=clock.now)
    revoked_at: Mapped[datetime | None] = mapped_column(Timestamp)
