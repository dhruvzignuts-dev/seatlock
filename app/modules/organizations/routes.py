"""Web addresses for organizer teams and for the platform admin."""

import uuid

from fastapi import APIRouter, status

from app.core.database import DbSession
from app.core.pagination import Page, Paging
from app.modules.accounts.dependencies import PlatformAdmin, VerifiedUser
from app.modules.accounts.models import User
from app.modules.organizations import service
from app.modules.organizations.models import (
    Organization,
    OrganizationInvitation,
    OrganizationMember,
    OrganizationStatus,
)
from app.modules.organizations.schemas import (
    AcceptInvitationRequest,
    AdminOrganizationResponse,
    ChangeMemberRoleRequest,
    ChangeOrganizationStatusRequest,
    InvitationResponse,
    InviteMemberRequest,
    JoinedTeamResponse,
    MemberResponse,
    OrganizationRequest,
    OrganizationResponse,
)

router = APIRouter(tags=["Organizations"])
admin_router = APIRouter(prefix="/admin", tags=["Platform admin"])


@router.post(
    "/organizations", status_code=status.HTTP_201_CREATED, response_model=OrganizationResponse
)
def create_organization(
    body: OrganizationRequest, current: VerifiedUser, db: DbSession
) -> Organization:
    """Apply as an organizer. An admin must approve it before you can publish events."""
    return service.create_organization(db, current.user, body.name)


@router.get("/organizations/{organization_id}", response_model=OrganizationResponse)
def read_organization(
    organization_id: uuid.UUID, current: VerifiedUser, db: DbSession
) -> Organization:
    """Owner only."""
    return service.get_organization(db, current.user, organization_id)


@router.patch("/organizations/{organization_id}", response_model=OrganizationResponse)
def rename_organization(
    organization_id: uuid.UUID, body: OrganizationRequest, current: VerifiedUser, db: DbSession
) -> Organization:
    """Owner only."""
    return service.rename_organization(db, current.user, organization_id, body.name)


@router.get("/organizations/{organization_id}/invitations")
def list_invitations(
    organization_id: uuid.UUID, current: VerifiedUser, db: DbSession, page: Paging
) -> Page[InvitationResponse]:
    """Owner only."""
    items, next_cursor = service.list_invitations(db, current.user, organization_id, page)
    return Page(
        items=[InvitationResponse.model_validate(item) for item in items], next_cursor=next_cursor
    )


@router.post(
    "/organizations/{organization_id}/invitations",
    status_code=status.HTTP_201_CREATED,
    response_model=InvitationResponse,
)
def invite_member(
    organization_id: uuid.UUID, body: InviteMemberRequest, current: VerifiedUser, db: DbSession
) -> OrganizationInvitation:
    """Owner only. Replaces an older open invitation to the same email."""
    return service.invite_member(db, current.user, organization_id, body.email, body.role)


@router.post("/invitations/accept")
def accept_invitation(
    body: AcceptInvitationRequest, current: VerifiedUser, db: DbSession
) -> JoinedTeamResponse:
    """Join a team with the token from the invitation email."""
    member, organization = service.accept_invitation(db, current.user, body.token)
    return JoinedTeamResponse(
        member_id=member.id,
        organization_id=organization.id,
        organization_name=organization.name,
        role=member.role,
    )


@router.get("/organizations/{organization_id}/members")
def list_members(
    organization_id: uuid.UUID, current: VerifiedUser, db: DbSession, page: Paging
) -> Page[MemberResponse]:
    """Owner only. Shows active members."""
    items, next_cursor = service.list_members(db, current.user, organization_id, page)
    return Page(
        items=[_member_response(member, user) for member, user in items], next_cursor=next_cursor
    )


@router.patch("/organizations/{organization_id}/members/{member_id}")
def change_member_role(
    organization_id: uuid.UUID,
    member_id: uuid.UUID,
    body: ChangeMemberRoleRequest,
    current: VerifiedUser,
    db: DbSession,
) -> MemberResponse:
    """Owner only."""
    member, user = service.change_member_role(
        db, current.user, organization_id, member_id, body.role
    )
    return _member_response(member, user)


@router.delete(
    "/organizations/{organization_id}/members/{member_id}", status_code=status.HTTP_204_NO_CONTENT
)
def remove_member(
    organization_id: uuid.UUID, member_id: uuid.UUID, current: VerifiedUser, db: DbSession
) -> None:
    """Owner only. The person loses access immediately."""
    service.remove_member(db, current.user, organization_id, member_id)


@admin_router.get("/organizations")
def list_all_organizations(
    admin: PlatformAdmin, db: DbSession, page: Paging, status: OrganizationStatus | None = None
) -> Page[AdminOrganizationResponse]:
    """Admin only. Use `?status=PENDING` to see the applications waiting for approval."""
    items, next_cursor = service.list_all_organizations(db, status, page)
    return Page(items=[_admin_response(*item) for item in items], next_cursor=next_cursor)


@admin_router.patch("/organizations/{organization_id}")
def change_organization_status(
    organization_id: uuid.UUID,
    body: ChangeOrganizationStatusRequest,
    admin: PlatformAdmin,
    db: DbSession,
) -> AdminOrganizationResponse:
    """Admin only. Approve, suspend or reactivate an organizer."""
    organization, email = service.change_organization_status(
        db, admin.user, organization_id, body.status, body.reason
    )
    return _admin_response(organization, email)


def _member_response(member: OrganizationMember, user: User) -> MemberResponse:
    return MemberResponse(member_id=member.id, email=user.email_norm, role=member.role)


def _admin_response(organization: Organization, email: str) -> AdminOrganizationResponse:
    return AdminOrganizationResponse(
        id=organization.id,
        name=organization.name,
        status=organization.status,
        created_at=organization.created_at,
        created_by_email=email,
    )
