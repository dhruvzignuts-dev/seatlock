"""Tables for accounts and login."""

import uuid
from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class User(Base):
    """One person. Buyers, organizers, support and admins all have one account here."""

    __tablename__ = "users"
    # The database refuses any other value.
    __table_args__ = (
        CheckConstraint(
            "platform_role IN ('USER', 'SUPPORT', 'ADMIN')", name="platform_role_allowed"
        ),
        CheckConstraint("status IN ('ACTIVE', 'DISABLED')", name="status_allowed"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    email_norm: Mapped[str] = mapped_column(Text, unique=True)
    password_hash: Mapped[str] = mapped_column(Text)
    platform_role: Mapped[str] = mapped_column(Text, default="USER")
    status: Mapped[str] = mapped_column(Text, default="ACTIVE")
    # "| None" means this field can be empty.
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )