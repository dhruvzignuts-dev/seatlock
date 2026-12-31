"""Tables for refunds and support requests. Created in step 1; used from step 7."""

import uuid
from datetime import datetime
from enum import StrEnum

from sqlalchemy import BigInteger, ForeignKey, Index, Text, UniqueConstraint, text
from sqlalchemy.orm import Mapped, mapped_column

from app.core import clock
from app.core.database import Base, Timestamp, allowed_values


class RefundStatus(StrEnum):
    """Used by a refund and by each attempt to send it."""

    PENDING = "PENDING"
    SUCCEEDED = "SUCCEEDED"
    FAILED = "FAILED"


class RefundRequestStatus(StrEnum):
    OPEN = "OPEN"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"


class Refund(Base):
    """The full amount owed back for one payment."""

    __tablename__ = "refunds"
    __table_args__ = (UniqueConstraint("payment_id"), allowed_values("status", RefundStatus))

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    payment_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("payments.id"))
    approved_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    amount_minor: Mapped[int] = mapped_column(BigInteger)
    reason: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text, default=RefundStatus.PENDING)
    created_at: Mapped[datetime] = mapped_column(Timestamp, default=clock.now)


class RefundAttempt(Base):
    """One try at sending a refund through Stripe."""

    __tablename__ = "refund_attempts"
    __table_args__ = (
        UniqueConstraint("provider_key"),
        UniqueConstraint("stripe_refund_id"),
        # A new attempt is possible only after the previous one has clearly failed.
        Index(
            "uq_refund_attempts_one_unfailed",
            "refund_id",
            unique=True,
            postgresql_where=text("status IN ('PENDING', 'SUCCEEDED')"),
        ),
        allowed_values("status", RefundStatus),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    refund_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("refunds.id"))
    provider_key: Mapped[str] = mapped_column(Text)
    stripe_refund_id: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text, default=RefundStatus.PENDING)
    last_error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(Timestamp, default=clock.now)


class RefundRequest(Base):
    """A refund request filed by support and decided by finance."""

    __tablename__ = "refund_requests"
    __table_args__ = (
        Index(
            "uq_refund_requests_one_open",
            "order_id",
            unique=True,
            postgresql_where=text("status = 'OPEN'"),
        ),
        allowed_values("status", RefundRequestStatus),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    order_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("orders.id"))
    requested_by: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))
    reason: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text, default=RefundRequestStatus.OPEN)
    created_at: Mapped[datetime] = mapped_column(Timestamp, default=clock.now)
    decided_at: Mapped[datetime | None] = mapped_column(Timestamp)
