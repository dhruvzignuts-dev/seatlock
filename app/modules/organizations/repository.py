"""Database queries for organizer teams. No business rules here."""

import uuid

from sqlalchemy import Row, Select, func, select
from sqlalchemy.orm import Session

from app.modules.accounts.models import User
from app.modules.organizations.models import (
    InvitationStatus,
    MembershipStatus,
    Organization,
    OrganizationInvitation,
    OrganizationMember,
    OrganizationRole,
    OrganizationStatus,
)


def lock_organization(db: Session, organization_id: uuid.UUID) -> Organization | None:
    """Lock an organization, so that team changes and publishing happen one at a time.

    `key_share=True` still allows other transactions to add rows that point at it.
    `populate_existing` replaces values we read before waiting for the lock.
    """
    return db.scalar(
        select(Organization)
        .where(Organization.id == organization_id)
        .with_for_update(key_share=True)
        .execution_options(populate_existing=True)
    )


def find_active_membership(
    db: Session, user_id: uuid.UUID, organization_id: uuid.UUID
) -> Row[tuple[OrganizationMember, Organization]] | None:
    return db.execute(
        select(OrganizationMember, Organization)
        .join(Organization, Organization.id == OrganizationMember.organization_id)
        .where(
            OrganizationMember.user_id == user_id,
            OrganizationMember.organization_id == organization_id,
            OrganizationMember.status == MembershipStatus.ACTIVE,
        )
        .execution_options(populate_existing=True)
    ).one_or_none()


def list_memberships_of_user(
    db: Session, user_id: uuid.UUID
) -> list[Row[tuple[OrganizationMember, Organization]]]:
    query = (
        select(OrganizationMember, Organization)
        .join(Organization, Organization.id == OrganizationMember.organization_id)
        .where(
            OrganizationMember.user_id == user_id,
            OrganizationMember.status == MembershipStatus.ACTIVE,
        )
        .order_by(Organization.name, Organization.id)
    )
    return list(db.execute(query).all())


def find_membership_of_any_status(
    db: Session, user_id: uuid.UUID, organization_id: uuid.UUID
) -> OrganizationMember | None:
    """Also finds former members, whose old row is reused when they come back."""
    return db.scalar(
        select(OrganizationMember).where(
            OrganizationMember.user_id == user_id,
            OrganizationMember.organization_id == organization_id,
        )
    )


def find_active_member(
    db: Session, organization_id: uuid.UUID, member_id: uuid.UUID
) -> Row[tuple[OrganizationMember, User]] | None:
    """Look inside one organization only, so another team's member ID finds nothing."""
    return db.execute(
        select(OrganizationMember, User)
        .join(User, User.id == OrganizationMember.user_id)
        .where(
            OrganizationMember.id == member_id,
            OrganizationMember.organization_id == organization_id,
            OrganizationMember.status == MembershipStatus.ACTIVE,
        )
        .execution_options(populate_existing=True)
    ).one_or_none()


def is_active_member_email(db: Session, organization_id: uuid.UUID, email: str) -> bool:
    member_id = db.scalar(
        select(OrganizationMember.id)
        .join(User, User.id == OrganizationMember.user_id)
        .where(
            OrganizationMember.organization_id == organization_id,
            OrganizationMember.status == MembershipStatus.ACTIVE,
            User.email_norm == email,
        )
    )
    return member_id is not None


def count_owners(db: Session, organization_id: uuid.UUID) -> int:
    query = select(func.count()).where(
        OrganizationMember.organization_id == organization_id,
        OrganizationMember.role == OrganizationRole.OWNER,
        OrganizationMember.status == MembershipStatus.ACTIVE,
    )
    return db.scalar(query) or 0


def members_query(organization_id: uuid.UUID) -> Select[tuple[OrganizationMember, User]]:
    return (
        select(OrganizationMember, User)
        .join(User, User.id == OrganizationMember.user_id)
        .where(
            OrganizationMember.organization_id == organization_id,
            OrganizationMember.status == MembershipStatus.ACTIVE,
        )
    )


def invitations_query(organization_id: uuid.UUID) -> Select[tuple[OrganizationInvitation]]:
    return select(OrganizationInvitation).where(
        OrganizationInvitation.organization_id == organization_id
    )


def organizations_query(
    status: OrganizationStatus | None,
) -> Select[tuple[Organization, str]]:
    """Every organization with its creator's email, for platform admins."""
    query = select(Organization, User.email_norm).join(User, User.id == Organization.created_by)
    return query.where(Organization.status == status) if status else query


def find_open_invitation(
    db: Session, organization_id: uuid.UUID, email: str
) -> OrganizationInvitation | None:
    return db.scalar(
        select(OrganizationInvitation).where(
            OrganizationInvitation.organization_id == organization_id,
            OrganizationInvitation.email_norm == email,
            OrganizationInvitation.status == InvitationStatus.OPEN,
        )
    )


def find_organization_id_of_invitation(db: Session, token_hash: str) -> uuid.UUID | None:
    return db.scalar(
        select(OrganizationInvitation.organization_id).where(
            OrganizationInvitation.token_hash == token_hash
        )
    )


def lock_invitation_by_token(db: Session, token_hash: str) -> OrganizationInvitation | None:
    return db.scalar(
        select(OrganizationInvitation)
        .where(OrganizationInvitation.token_hash == token_hash)
        .with_for_update()
    )


def lock_invitation(db: Session, invitation_id: uuid.UUID) -> OrganizationInvitation | None:
    return db.scalar(
        select(OrganizationInvitation)
        .where(OrganizationInvitation.id == invitation_id)
        .with_for_update()
    )
