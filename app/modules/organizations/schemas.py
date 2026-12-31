"""Request and response bodies for organizer teams."""

import uuid
from datetime import datetime
from typing import Annotated

from pydantic import Field, StringConstraints

from app.core.schemas import Email, RequestBody, ResponseBody, ShortText
from app.modules.organizations.models import (
    InvitationStatus,
    OrganizationRole,
    OrganizationStatus,
)


class OrganizationRequest(RequestBody):
    """Used to create an organization and to rename it. The name is the only editable field."""

    name: ShortText


class OrganizationResponse(ResponseBody):
    id: uuid.UUID
    name: str
    status: OrganizationStatus
    created_at: datetime


class AdminOrganizationResponse(OrganizationResponse):
    created_by_email: str


class ChangeOrganizationStatusRequest(RequestBody):
    status: OrganizationStatus
    reason: ShortText = Field(description="Saved in the audit history")


class InviteMemberRequest(RequestBody):
    email: Email
    # Only team roles are accepted here, so an invitation can never create a platform admin.
    role: OrganizationRole


class InvitationResponse(ResponseBody):
    """Never includes the token. Only the invited person receives it, by email."""

    id: uuid.UUID
    email: str = Field(validation_alias="email_norm")
    role: OrganizationRole
    status: InvitationStatus
    expires_at: datetime


class AcceptInvitationRequest(RequestBody):
    token: Annotated[str, StringConstraints(min_length=1, max_length=200)]


class JoinedTeamResponse(ResponseBody):
    member_id: uuid.UUID
    organization_id: uuid.UUID
    organization_name: str
    role: OrganizationRole


class ChangeMemberRoleRequest(RequestBody):
    role: OrganizationRole


class MemberResponse(ResponseBody):
    member_id: uuid.UUID
    email: str
    role: OrganizationRole
