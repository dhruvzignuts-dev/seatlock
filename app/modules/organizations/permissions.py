"""The one place that decides what a team member may do.

The rule for every team action:

1. The organization always comes from the record itself, for example `event.organization_id`.
   We never trust an organization ID that the caller could choose freely.
2. Not a member: answer 404, as if the record did not exist. This way nobody can discover
   another team's records by guessing IDs.
3. A member with the wrong role: answer 403, because they already know the record exists.
"""

import uuid

from sqlalchemy.orm import Session

from app.core.errors import ForbiddenError, NotFoundError
from app.modules.accounts.models import User
from app.modules.organizations import repository
from app.modules.organizations.models import Organization, OrganizationRole, OrganizationStatus

# Roles that may create and edit events, ticket types and gate assignments.
EVENT_TEAM = (OrganizationRole.OWNER, OrganizationRole.MANAGER)


def require_role(
    db: Session,
    user: User,
    organization_id: uuid.UUID,
    *allowed_roles: OrganizationRole,
    what: str = "Organization",
) -> Organization:
    """Return the organization if the user may act for it. Raise an error if not.

    `what` names the record in the 404 message, such as "Event".
    """
    found = repository.find_active_membership(db, user.id, organization_id)
    if found is None:
        raise NotFoundError(what)

    member, organization = found
    if organization.status == OrganizationStatus.SUSPENDED:
        raise ForbiddenError("ORGANIZATION_SUSPENDED", "This organization is suspended.")
    if member.role not in allowed_roles:
        raise ForbiddenError("NOT_ALLOWED", "Your role in this organization does not allow this.")
    return organization


def has_role(
    db: Session, user: User | None, organization_id: uuid.UUID, *allowed_roles: OrganizationRole
) -> bool:
    """Like `require_role`, but answers yes or no. Used on pages that are also public."""
    if user is None:
        return False
    found = repository.find_active_membership(db, user.id, organization_id)
    if found is None:
        return False
    member, organization = found
    return organization.status != OrganizationStatus.SUSPENDED and member.role in allowed_roles
