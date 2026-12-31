"""Tables for tickets and gate scans. Created in step 1; used from steps 4 and 6."""

import uuid
from datetime import datetime
from enum import StrEnum

from sqlalchemy import ForeignKeyConstraint, Index, Text, UniqueConstraint, text
from sqlalchemy.orm import Mapped, mapped_column

from app.core import clock
from app.core.database import Base, Timestamp, allowed_values


class TicketStatus(StrEnum):
    VALID = "VALID"
    USED = "USED"
    VOID = "VOID"


class Ticket(Base):
    """One entry right. Two tickets in one order are two rows."""

    __tablename__ = "tickets"
    __table_args__ = (
        # A retry cannot create ticket number 1 of the same line twice.
        UniqueConstraint("order_item_id", "unit_no"),
        UniqueConstraint("id", "event_id"),  # Needed by check_ins.
        ForeignKeyConstraint(
            ["order_item_id", "event_id"], ["order_items.id", "order_items.event_id"]
        ),
        allowed_values("status", TicketStatus),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    order_item_id: Mapped[uuid.UUID] = mapped_column()
    event_id: Mapped[uuid.UUID] = mapped_column()
    unit_no: Mapped[int] = mapped_column()
    qr_version: Mapped[int] = mapped_column(default=1)
    status: Mapped[str] = mapped_column(Text, default=TicketStatus.VALID)
    issued_at: Mapped[datetime] = mapped_column(Timestamp, default=clock.now)
    used_at: Mapped[datetime | None] = mapped_column(Timestamp)


class CheckIn(Base):
    """One scan at the gate, whether the person was admitted or refused.

    `result` has no fixed list yet, because the exact set of refusals is decided in step 6.
    """

    __tablename__ = "check_ins"
    __table_args__ = (
        UniqueConstraint("staff_id", "client_scan_id"),
        ForeignKeyConstraint(["staff_id", "event_id"], ["event_staff.id", "event_staff.event_id"]),
        # ticket_id may be empty for an unreadable code. PostgreSQL then skips this link.
        ForeignKeyConstraint(["ticket_id", "event_id"], ["tickets.id", "tickets.event_id"]),
        # Even if two gates scan at the same moment, only one ADMITTED row can exist.
        Index(
            "uq_check_ins_one_admission",
            "ticket_id",
            unique=True,
            postgresql_where=text("result = 'ADMITTED'"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    staff_id: Mapped[uuid.UUID] = mapped_column()
    event_id: Mapped[uuid.UUID] = mapped_column()
    ticket_id: Mapped[uuid.UUID | None] = mapped_column()
    client_scan_id: Mapped[uuid.UUID] = mapped_column()
    request_hash: Mapped[str] = mapped_column(Text)
    gate_name: Mapped[str] = mapped_column(Text)
    result: Mapped[str] = mapped_column(Text)
    scanned_at: Mapped[datetime] = mapped_column(Timestamp, default=clock.now)
