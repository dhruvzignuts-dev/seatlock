"""Request and response bodies for accounts."""

import uuid
from datetime import datetime
from typing import Annotated

from pydantic import ConfigDict, Field, StringConstraints

from app.core.schemas import Email, RequestBody, ResponseBody
from app.modules.accounts.models import PlatformRole
from app.modules.organizations.models import OrganizationRole, OrganizationStatus

# Length matters more than special characters. The upper limit stops someone from sending a
# huge password to keep the server busy.
NewPassword = Annotated[str, StringConstraints(min_length=10, max_length=128)]
SecretToken = Annotated[str, StringConstraints(min_length=1, max_length=200)]


class SignUpRequest(RequestBody):
    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={
            "example": {"email": "riya@example.com", "password": "choose-a-long-password"}
        },
    )

    email: Email
    password: NewPassword


class LoginRequest(RequestBody):
    email: Email
    # No minimum length here: a short password is simply wrong, not badly formatted.
    password: Annotated[str, StringConstraints(max_length=128)]


class TokenRequest(RequestBody):
    token: SecretToken


class RefreshRequest(RequestBody):
    refresh_token: SecretToken


class ForgotPasswordRequest(RequestBody):
    email: Email


class ResetPasswordRequest(RequestBody):
    token: SecretToken
    new_password: NewPassword


class AccountResponse(ResponseBody):
    id: uuid.UUID
    email: str = Field(validation_alias="email_norm")
    verified_at: datetime | None
    created_at: datetime


class LoginResponse(ResponseBody):
    access_token: str
    refresh_token: str
    token_type: str = "Bearer"  # noqa: S105 - the name of the scheme, not a secret
    expires_in: int = Field(description="Seconds until the access token expires")


class MembershipSummary(ResponseBody):
    member_id: uuid.UUID
    organization_id: uuid.UUID
    organization_name: str
    organization_status: OrganizationStatus
    role: OrganizationRole


class MyAccountResponse(AccountResponse):
    platform_role: PlatformRole
    memberships: list[MembershipSummary]
