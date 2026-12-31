"""Reusable checks that a route can ask for.

A route declares what it needs, for example `current: VerifiedUser`. FastAPI runs the check
first, and the route only starts if the check passes.
"""

from typing import Annotated

from fastapi import Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.core.database import DbSession
from app.core.errors import ForbiddenError, UnauthorizedError
from app.modules.accounts import service
from app.modules.accounts.models import PlatformRole
from app.modules.accounts.service import SignedInUser

# Adds the "Authorize" button to Swagger. auto_error=False lets us send our own error format.
bearer_header = HTTPBearer(auto_error=False, description="Paste the access_token from login")
BearerHeader = Annotated[HTTPAuthorizationCredentials | None, Depends(bearer_header)]


def get_optional_user(db: DbSession, header: BearerHeader) -> SignedInUser | None:
    """For public pages that show more to team members. A bad token is still an error."""
    return service.authenticate(db, header.credentials) if header else None


def get_current_user(
    user: Annotated[SignedInUser | None, Depends(get_optional_user)],
) -> SignedInUser:
    if user is None:
        raise UnauthorizedError("NOT_SIGNED_IN", "Please sign in to continue.")
    return user


def get_verified_user(
    current: Annotated[SignedInUser, Depends(get_current_user)],
) -> SignedInUser:
    if current.user.verified_at is None:
        raise ForbiddenError("EMAIL_NOT_VERIFIED", "Please verify your email address first.")
    return current


def get_platform_admin(
    current: Annotated[SignedInUser, Depends(get_verified_user)],
) -> SignedInUser:
    if current.user.platform_role != PlatformRole.ADMIN:
        raise ForbiddenError("NOT_ALLOWED", "Only a platform admin can do this.")
    return current


OptionalUser = Annotated[SignedInUser | None, Depends(get_optional_user)]
CurrentUser = Annotated[SignedInUser, Depends(get_current_user)]
VerifiedUser = Annotated[SignedInUser, Depends(get_verified_user)]
PlatformAdmin = Annotated[SignedInUser, Depends(get_platform_admin)]
