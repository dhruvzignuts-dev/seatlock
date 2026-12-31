"""Table for payments. Created in step 1; used from step 5."""

import uuid
from datetime import datetime
from enum import StrEnum

from sqlalchemy import BigInteger, ForeignKey, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core import clock
from app.core.database import Base, Timestamp, allowed_values


class PaymentStatus(StrEnum):
    CREATING = "CREATING"  # Saved here, but Stripe has not answered yet.
    OPEN = "OPEN"
    SUCCEEDED = "SUCCEEDED"
    EXPIRED = "EXPIRED"
    NEEDS_REVIEW = "NEEDS_REVIEW"  # The amount or identity does not match. Issue no tickets.


class Payment(Base):
    """The Stripe payment for one order. Free orders have none."""

    __tablename__ = "payments"
    __table_args__ = (
        UniqueConstraint("order_id"),
        UniqueConstraint("session_id"),
        UniqueConstraint("intent_id"),
        allowed_values("status", PaymentStatus),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    order_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("orders.id"))
    session_id: Mapped[str | None] = mapped_column(Text)
    intent_id: Mapped[str | None] = mapped_column(Text)
    amount_minor: Mapped[int] = mapped_column(BigInteger)
    currency: Mapped[str] = mapped_column(Text, default="INR")
    status: Mapped[str] = mapped_column(Text, default=PaymentStatus.CREATING)
    created_at: Mapped[datetime] = mapped_column(Timestamp, default=clock.now)
    dispute_status: Mapped[str | None] = mapped_column(Text)
