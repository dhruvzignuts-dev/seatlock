"""Tables for organizer teams."""

import uuid
from datetime import datetime
from enum import StrEnum

from sqlalchemy import ForeignKey, Index, Text, UniqueConstraint, text
from sqlalchemy.orm import Mapped, mapped_column

from app.core import clock
from app.core.database import Base, Timestamp, allowed_values


class OrganizationStatus(StrEnum):
    PENDING = "PENDING"  # Waiting for a platform admin. Can prepare drafts, cannot publish.
    ACTIVE = "ACTIVE"
    SUSPENDED = "SUSPENDED"  # Team access and new sales are blocked.


class OrganizationRole(StrEnum):
    """What a person may do inside one organization."""

    OWNER = "OWNER"
    MANAGER = "MANAGER"
    FINANCE = "FINANCE"
    GATE_STAFF = "GATE_STAFF"


class MembershipStatus(StrEnum):
    ACTIVE = "ACTIVE"
    INACTIVE = "INACTIVE"  # Former member. Kept so that old history still makes sense.


class InvitationStatus(StrEnum):
    OPEN = "OPEN"
    ACCEPTED = "ACCEPTED"
    REPLACED = "REPLACED"  # A newer invitation was sent to the same address.


class Organization(Base):
    """An organizer team that runs events."""

    __tablename__ = "organizations"
    __table_args__ = (allowed_values("status", OrganizationStatus),)

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    created_by: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))
    name: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text, default=OrganizationStatus.PENDING)
    created_at: Mapped[datetime] = mapped_column(Timestamp, default=clock.now)


class OrganizationMember(Base):
    """Joins a person to an organization with one role."""

    __tablename__ = "organization_members"
    __table_args__ = (
        UniqueConstraint("organization_id", "user_id"),
        # Looks unnecessary because id is already unique, but event_staff needs it: a
        # two-column foreign key must point at a two-column unique rule.
        UniqueConstraint("id", "organization_id"),
        allowed_values("role", OrganizationRole),
        allowed_values("status", MembershipStatus),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    organization_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id"))
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), index=True)
    role: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text, default=MembershipStatus.ACTIVE)


class OrganizationInvitation(Base):
    """An emailed invitation to join a team."""

    __tablename__ = "organization_invitations"
    __table_args__ = (
        UniqueConstraint("token_hash"),
        allowed_values("role", OrganizationRole),
        allowed_values("status", InvitationStatus),
        # At most one open invitation for each person and team.
        Index(
            "uq_organization_invitations_one_open",
            "organization_id",
            "email_norm",
            unique=True,
            postgresql_where=text("status = 'OPEN'"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    organization_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id"))
    invited_by: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))
    email_norm: Mapped[str] = mapped_column(Text)
    role: Mapped[str] = mapped_column(Text)
    token_hash: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text, default=InvitationStatus.OPEN)
    expires_at: Mapped[datetime] = mapped_column(Timestamp)
