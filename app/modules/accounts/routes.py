"""Web addresses for accounts. Each route only passes data to the service and back."""

from fastapi import APIRouter, status

from app.core.database import DbSession
from app.core.schemas import MessageResponse
from app.modules.accounts import service
from app.modules.accounts.dependencies import CurrentUser
from app.modules.accounts.models import User
from app.modules.accounts.schemas import (
    AccountResponse,
    ForgotPasswordRequest,
    LoginRequest,
    LoginResponse,
    MembershipSummary,
    MyAccountResponse,
    RefreshRequest,
    ResetPasswordRequest,
    SignUpRequest,
    TokenRequest,
)
from app.modules.accounts.service import LoginTokens
from app.modules.organizations import repository as organizations_repository

router = APIRouter(prefix="/auth", tags=["Accounts"])


@router.post("/signup", status_code=status.HTTP_201_CREATED, response_model=AccountResponse)
def sign_up(body: SignUpRequest, db: DbSession) -> User:
    """Create an account. A verification token is sent by email."""
    return service.sign_up(db, body.email, body.password)


@router.post("/verify-email")
def verify_email(body: TokenRequest, db: DbSession) -> MessageResponse:
    """Confirm the email address with the token from the email."""
    service.verify_email(db, body.token)
    return MessageResponse(message="Your email address is verified.")


@router.post("/login", response_model=LoginResponse)
def log_in(body: LoginRequest, db: DbSession) -> LoginTokens:
    """Sign in. Send the access token with later requests as `Authorization: Bearer <token>`."""
    return service.log_in(db, body.email, body.password)


@router.post("/refresh", response_model=LoginResponse)
def refresh_login(body: RefreshRequest, db: DbSession) -> LoginTokens:
    """Get new tokens before the access token expires. The old refresh token stops working."""
    return service.refresh_login(db, body.refresh_token)


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def log_out(current: CurrentUser, db: DbSession) -> None:
    """End this login. Other devices stay signed in."""
    service.log_out(db, current.user.id, current.session_id)


@router.post("/forgot-password", status_code=status.HTTP_202_ACCEPTED)
def forgot_password(body: ForgotPasswordRequest, db: DbSession) -> MessageResponse:
    """Ask for a reset email. The answer is the same whether or not the account exists."""
    service.request_password_reset(db, body.email)
    return MessageResponse(message="If an account exists for this email, we have sent a token.")


@router.post("/reset-password")
def reset_password(body: ResetPasswordRequest, db: DbSession) -> MessageResponse:
    """Set a new password with the token from the email. Signs you out on all devices."""
    service.reset_password(db, body.token, body.new_password)
    return MessageResponse(message="Your password was changed. Please sign in again.")


@router.get("/me")
def read_my_account(current: CurrentUser, db: DbSession) -> MyAccountResponse:
    """Your own account, and your role in each organization."""
    user = current.user
    memberships = organizations_repository.list_memberships_of_user(db, user.id)
    return MyAccountResponse(
        email_norm=user.email_norm,
        id=user.id,
        verified_at=user.verified_at,
        created_at=user.created_at,
        platform_role=user.platform_role,
        memberships=[
            MembershipSummary(
                member_id=member.id,
                organization_id=organization.id,
                organization_name=organization.name,
                organization_status=organization.status,
                role=member.role,
            )
            for member, organization in memberships
        ],
    )
