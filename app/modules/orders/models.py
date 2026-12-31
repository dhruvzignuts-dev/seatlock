"""Tables for orders. Created in step 1 so the schema is complete; used from step 4."""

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
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core import clock
from app.core.database import Base, Timestamp, allowed_values


class OrderStatus(StrEnum):
    PENDING = "PENDING"  # Tickets are held while the buyer pays.
    CLOSING = "CLOSING"  # Time is up, but a payment might still arrive.
    CONFIRMED = "CONFIRMED"
    EXPIRED = "EXPIRED"
    CANCELLED = "CANCELLED"


class Order(Base):
    """One purchase by one buyer for one event.

    There is no separate table for the buyer limit. It is counted from the PENDING, CLOSING
    and CONFIRMED orders found through the (buyer_id, event_id) index.
    """

    __tablename__ = "orders"
    __table_args__ = (
        UniqueConstraint("id", "event_id"),  # Needed by order_items.
        Index(None, "buyer_id", "event_id"),
        # A buyer can have only one unfinished order for each event.
        Index(
            "uq_orders_one_live_hold",
            "buyer_id",
            "event_id",
            unique=True,
            postgresql_where=text("status IN ('PENDING', 'CLOSING')"),
        ),
        Index(None, "event_id"),
        allowed_values("status", OrderStatus),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    buyer_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))
    event_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("events.id"))
    status: Mapped[str] = mapped_column(Text, default=OrderStatus.PENDING)
    currency: Mapped[str] = mapped_column(Text, default="INR")
    total_minor: Mapped[int] = mapped_column(BigInteger)
    hold_expires_at: Mapped[datetime] = mapped_column(Timestamp)
    created_at: Mapped[datetime] = mapped_column(Timestamp, default=clock.now)
    confirmed_at: Mapped[datetime | None] = mapped_column(Timestamp)
    close_reason: Mapped[str | None] = mapped_column(Text)


class OrderItem(Base):
    """One line of an order, such as "2 Standard tickets"."""

    __tablename__ = "order_items"
    __table_args__ = (
        UniqueConstraint("order_id", "ticket_type_id"),
        UniqueConstraint("id", "event_id"),  # Needed by tickets.
        # Both links include event_id, so one order cannot mix tickets of different events.
        ForeignKeyConstraint(["order_id", "event_id"], ["orders.id", "orders.event_id"]),
        ForeignKeyConstraint(
            ["ticket_type_id", "event_id"], ["ticket_types.id", "ticket_types.event_id"]
        ),
        CheckConstraint("quantity > 0", name="quantity_positive"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    order_id: Mapped[uuid.UUID] = mapped_column()
    event_id: Mapped[uuid.UUID] = mapped_column()
    ticket_type_id: Mapped[uuid.UUID] = mapped_column()
    quantity: Mapped[int] = mapped_column()
    unit_price_minor: Mapped[int] = mapped_column(BigInteger)
