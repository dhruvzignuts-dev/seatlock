"""Business rules for organizer teams.

Actions that change a team lock the organization row first. Two owners removing each other
at the same moment then run one after the other, and the second one is refused.
"""

import uuid
from collections.abc import Sequence
from datetime import timedelta

from sqlalchemy.orm import Session

from app.core import clock, security
from app.core.config import get_settings
from app.core.errors import BadRequestError, ConflictError, ForbiddenError, NotFoundError
from app.core.pagination import PageRequest, fetch_page
from app.modules.accounts.models import User
from app.modules.audit import service as audit
from app.modules.audit.service import AuditAction
from app.modules.events import repository as events_repository
from app.modules.jobs import outbox
from app.modules.jobs.outbox import Topic
from app.modules.organizations import repository
from app.modules.organizations.models import (
    InvitationStatus,
    MembershipStatus,
    Organization,
    OrganizationInvitation,
    OrganizationMember,
    OrganizationRole,
    OrganizationStatus,
)
from app.modules.organizations.permissions import require_role

# From each status, the statuses an admin may move an organization to.
ALLOWED_STATUS_CHANGES = {
    OrganizationStatus.PENDING: {OrganizationStatus.ACTIVE},
    OrganizationStatus.ACTIVE: {OrganizationStatus.SUSPENDED},
    OrganizationStatus.SUSPENDED: {OrganizationStatus.ACTIVE},
}


# ---------------------------------------------------------------------------
# Organization
# ---------------------------------------------------------------------------


def create_organization(db: Session, user: User, name: str) -> Organization:
    """Apply to become an organizer. The applicant becomes the first owner."""
    organization = Organization(created_by=user.id, name=name)
    db.add(organization)
    db.flush()  # Insert the organization first, because the membership points at it.
    db.add(
        OrganizationMember(
            organization_id=organization.id, user_id=user.id, role=OrganizationRole.OWNER
        )
    )
    audit.record(
        db,
        AuditAction.ORGANIZATION_CREATED,
        entity_type="organization",
        entity_id=organization.id,
        actor_id=user.id,
        organization_id=organization.id,
    )
    db.commit()
    return organization


def get_organization(db: Session, user: User, organization_id: uuid.UUID) -> Organization:
    return require_role(db, user, organization_id, OrganizationRole.OWNER)


def rename_organization(
    db: Session, user: User, organization_id: uuid.UUID, name: str
) -> Organization:
    organization = _lock_as_owner(db, user, organization_id)
    details = audit.describe_changes(organization, {"name": name})
    organization.name = name
    audit.record(
        db,
        AuditAction.ORGANIZATION_UPDATED,
        entity_type="organization",
        entity_id=organization.id,
        actor_id=user.id,
        organization_id=organization.id,
        details=details,
    )
    db.commit()
    return organization


# ---------------------------------------------------------------------------
# Platform admin
# ---------------------------------------------------------------------------


def list_all_organizations(
    db: Session, status: OrganizationStatus | None, page: PageRequest
) -> tuple[Sequence[tuple[Organization, str]], str | None]:
    query = repository.organizations_query(status)
    return fetch_page(db, query, page, Organization.created_at, Organization.id)


def change_organization_status(
    db: Session,
    admin: User,
    organization_id: uuid.UUID,
    new_status: OrganizationStatus,
    reason: str,
) -> tuple[Organization, str]:
    """Approve, suspend or reactivate an organizer. The route checks that this is an admin."""
    organization = repository.lock_organization(db, organization_id)
    if organization is None:
        raise NotFoundError("Organization")

    old_status = OrganizationStatus(organization.status)
    if new_status not in ALLOWED_STATUS_CHANGES[old_status]:
        raise ConflictError(
            "STATUS_CHANGE_NOT_ALLOWED",
            f"An organization cannot change from {old_status} to {new_status}.",
        )

    organization.status = new_status
    audit.record(
        db,
        AuditAction.ORGANIZATION_STATUS_CHANGED,
        entity_type="organization",
        entity_id=organization.id,
        actor_id=admin.id,
        organization_id=organization.id,
        details={"from": old_status, "to": new_status, "reason": reason},
    )
    db.commit()
    creator = db.get_one(User, organization.created_by)
    return organization, creator.email_norm


# ---------------------------------------------------------------------------
# Invitations
# ---------------------------------------------------------------------------


def list_invitations(
    db: Session, user: User, organization_id: uuid.UUID, page: PageRequest
) -> tuple[Sequence[OrganizationInvitation], str | None]:
    require_role(db, user, organization_id, OrganizationRole.OWNER)
    query = repository.invitations_query(organization_id)
    return fetch_page(db, query, page, OrganizationInvitation.expires_at, OrganizationInvitation.id)


def invite_member(
    db: Session, user: User, organization_id: uuid.UUID, email: str, role: OrganizationRole
) -> OrganizationInvitation:
    """Invite someone by email. A new invitation replaces an older open one."""
    _lock_as_owner(db, user, organization_id)
    if repository.is_active_member_email(db, organization_id, email):
        raise ConflictError("ALREADY_A_MEMBER", "This person is already in the team.")

    older = repository.find_open_invitation(db, organization_id, email)
    if older:
        older.status = InvitationStatus.REPLACED
        db.flush()  # Close the old one first: only one invitation may be open at a time.

    invitation = OrganizationInvitation(
        organization_id=organization_id,
        invited_by=user.id,
        email_norm=email,
        role=role,
        # Nobody knows this first token. The worker replaces it with the real one when it
        # sends the email, so the readable token is never stored.
        token_hash=security.hash_token(security.create_random_token()),
        expires_at=clock.now() + timedelta(days=get_settings().invitation_days),
    )
    db.add(invitation)
    db.flush()
    outbox.add_email_task(db, Topic.SEND_INVITATION_EMAIL, invitation.id)
    audit.record(
        db,
        AuditAction.MEMBER_INVITED,
        entity_type="invitation",
        entity_id=invitation.id,
        actor_id=user.id,
        organization_id=organization_id,
        details={"role": role},
    )
    db.commit()
    outbox.wake_worker()
    return invitation


def accept_invitation(
    db: Session, user: User, token: str
) -> tuple[OrganizationMember, Organization]:
    """Join a team. The invitation must be open, unexpired and sent to this person's email."""
    token_hash = security.hash_token(token)
    organization_id = repository.find_organization_id_of_invitation(db, token_hash)
    if organization_id is None:
        raise _invalid_invitation()

    # Lock in the same order as everywhere else: the organization, then the smaller record.
    organization = repository.lock_organization(db, organization_id)
    invitation = repository.lock_invitation_by_token(db, token_hash)
    if (
        organization is None
        or invitation is None
        or invitation.status != InvitationStatus.OPEN
        or invitation.expires_at <= clock.now()
        or invitation.email_norm != user.email_norm
    ):
        # One message for every reason, so a stolen token reveals nothing.
        raise _invalid_invitation()
    if organization.status == OrganizationStatus.SUSPENDED:
        raise ForbiddenError("ORGANIZATION_SUSPENDED", "This organization is suspended.")

    member = repository.find_membership_of_any_status(db, user.id, organization_id)
    if member is None:
        member = OrganizationMember(organization_id=organization_id, user_id=user.id)
        db.add(member)
    elif member.status == MembershipStatus.ACTIVE:
        raise ConflictError("ALREADY_A_MEMBER", "You are already in this team.")

    # A former member gets their old row back, now with the invited role.
    member.role = invitation.role
    member.status = MembershipStatus.ACTIVE
    invitation.status = InvitationStatus.ACCEPTED
    db.flush()
    audit.record(
        db,
        AuditAction.MEMBER_JOINED,
        entity_type="member",
        entity_id=member.id,
        actor_id=user.id,
        organization_id=organization_id,
        details={"role": member.role},
    )
    db.commit()
    return member, organization


# ---------------------------------------------------------------------------
# Members
# ---------------------------------------------------------------------------


def list_members(
    db: Session, user: User, organization_id: uuid.UUID, page: PageRequest
) -> tuple[Sequence[tuple[OrganizationMember, User]], str | None]:
    require_role(db, user, organization_id, OrganizationRole.OWNER)
    query = repository.members_query(organization_id)
    return fetch_page(db, query, page, User.email_norm, OrganizationMember.id)


def change_member_role(
    db: Session,
    user: User,
    organization_id: uuid.UUID,
    member_id: uuid.UUID,
    new_role: OrganizationRole,
) -> tuple[OrganizationMember, User]:
    _lock_as_owner(db, user, organization_id)
    member, member_user = _get_member(db, organization_id, member_id)
    if new_role == member.role:
        return member, member_user

    _keep_one_owner(db, member)
    if member.role == OrganizationRole.GATE_STAFF:
        # They no longer work at the gate, so old assignments must stop working.
        events_repository.revoke_assignments_of_member(db, member.id, clock.now())
    details = audit.describe_changes(member, {"role": new_role})
    member.role = new_role
    audit.record(
        db,
        AuditAction.MEMBER_ROLE_CHANGED,
        entity_type="member",
        entity_id=member.id,
        actor_id=user.id,
        organization_id=organization_id,
        details=details,
    )
    db.commit()
    return member, member_user


def remove_member(
    db: Session, user: User, organization_id: uuid.UUID, member_id: uuid.UUID
) -> None:
    """Deactivate a member. The row stays, because old scans and history point at it."""
    _lock_as_owner(db, user, organization_id)
    member, _ = _get_member(db, organization_id, member_id)
    _keep_one_owner(db, member)
    member.status = MembershipStatus.INACTIVE
    events_repository.revoke_assignments_of_member(db, member.id, clock.now())
    audit.record(
        db,
        AuditAction.MEMBER_REMOVED,
        entity_type="member",
        entity_id=member.id,
        actor_id=user.id,
        organization_id=organization_id,
        details={"role": member.role},
    )
    db.commit()


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _lock_as_owner(db: Session, user: User, organization_id: uuid.UUID) -> Organization:
    """Lock first and check the role second, so the role cannot change in between."""
    repository.lock_organization(db, organization_id)
    return require_role(db, user, organization_id, OrganizationRole.OWNER)


def _get_member(
    db: Session, organization_id: uuid.UUID, member_id: uuid.UUID
) -> tuple[OrganizationMember, User]:
    found = repository.find_active_member(db, organization_id, member_id)
    if found is None:
        raise NotFoundError("Member")
    member, member_user = found
    return member, member_user


def _keep_one_owner(db: Session, member: OrganizationMember) -> None:
    """Stop a change that would leave the organization without an owner."""
    is_owner = member.role == OrganizationRole.OWNER
    if is_owner and repository.count_owners(db, member.organization_id) == 1:
        raise ConflictError("LAST_OWNER", "An organization must keep at least one owner.")


def _invalid_invitation() -> BadRequestError:
    return BadRequestError(
        "INVALID_INVITATION", "This invitation is not valid for your account or has expired."
    )
