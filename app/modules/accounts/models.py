"""Tables for accounts and login. See docs/DATABASE.md for the meaning of each field."""

import uuid
from datetime import datetime
from enum import StrEnum

from sqlalchemy import ForeignKey, Index, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core import clock
from app.core.database import Base, Timestamp, allowed_values


class PlatformRole(StrEnum):
    """What a person may do across the whole platform. Team roles are separate."""

    USER = "USER"
    SUPPORT = "SUPPORT"
    ADMIN = "ADMIN"


class UserStatus(StrEnum):
    ACTIVE = "ACTIVE"
    DISABLED = "DISABLED"


class TokenPurpose(StrEnum):
    """An emailed token works only for the purpose it was created for."""

    VERIFY_EMAIL = "VERIFY_EMAIL"
    RESET_PASSWORD = "RESET_PASSWORD"  # noqa: S105 - a label, not a password


class User(Base):
    """One person. Buyers, organizers, support and admins all have one account here."""

    __tablename__ = "users"
    __table_args__ = (
        UniqueConstraint("email_norm"),
        allowed_values("platform_role", PlatformRole),
        allowed_values("status", UserStatus),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    email_norm: Mapped[str] = mapped_column(Text)
    password_hash: Mapped[str] = mapped_column(Text)
    platform_role: Mapped[str] = mapped_column(Text, default=PlatformRole.USER)
    status: Mapped[str] = mapped_column(Text, default=UserStatus.ACTIVE)
    verified_at: Mapped[datetime | None] = mapped_column(Timestamp)
    created_at: Mapped[datetime] = mapped_column(Timestamp, default=clock.now)


class UserToken(Base):
    """A one-time token sent by email. Only its hash is stored."""

    __tablename__ = "user_tokens"
    __table_args__ = (UniqueConstraint("token_hash"), allowed_values("purpose", TokenPurpose))

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), index=True)
    purpose: Mapped[str] = mapped_column(Text)
    token_hash: Mapped[str] = mapped_column(Text)
    expires_at: Mapped[datetime] = mapped_column(Timestamp)
    used_at: Mapped[datetime | None] = mapped_column(Timestamp)


class RefreshSession(Base):
    """One refresh token. All tokens from the same login share a `family_id`."""

    __tablename__ = "refresh_sessions"
    __table_args__ = (UniqueConstraint("token_hash"), Index(None, "family_id"))

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), index=True)
    token_hash: Mapped[str] = mapped_column(Text)
    family_id: Mapped[uuid.UUID] = mapped_column()
    expires_at: Mapped[datetime] = mapped_column(Timestamp)
    revoked_at: Mapped[datetime | None] = mapped_column(Timestamp)


class IdempotencyKey(Base):
    """Remembers a finished request, so a retry gets the same answer. Used from step 4."""

    __tablename__ = "idempotency_keys"
    __table_args__ = (UniqueConstraint("user_id", "operation", "key"),)

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))
    operation: Mapped[str] = mapped_column(Text)
    key: Mapped[str] = mapped_column(Text)
    request_hash: Mapped[str] = mapped_column(Text)
    result_id: Mapped[uuid.UUID | None] = mapped_column()
    http_status: Mapped[int | None] = mapped_column()
    expires_at: Mapped[datetime] = mapped_column(Timestamp)
