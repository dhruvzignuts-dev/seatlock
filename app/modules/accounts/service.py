"""Business rules for accounts and login.

Each public function is one complete action: it checks the rules, makes the changes and
commits once. If it raises an error before the commit, nothing is saved.

Actions that create or end sessions lock the user row first, so they take turns.
"""

import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy.orm import Session

from app.core import clock, security
from app.core.config import get_settings
from app.core.database import flush_or_raise
from app.core.errors import BadRequestError, ConflictError, UnauthorizedError
from app.modules.accounts import repository
from app.modules.accounts.models import RefreshSession, TokenPurpose, User, UserStatus, UserToken
from app.modules.audit import service as audit
from app.modules.audit.service import AuditAction
from app.modules.jobs import outbox
from app.modules.jobs.outbox import Topic


@dataclass(frozen=True)
class LoginTokens:
    """What the caller needs to stay signed in."""

    access_token: str
    refresh_token: str
    expires_in: int  # Seconds until the access token stops working.


@dataclass(frozen=True)
class SignedInUser:
    """The person making the request, and the login they are using."""

    user: User
    session_id: uuid.UUID


# ---------------------------------------------------------------------------
# Sign-up and email verification
# ---------------------------------------------------------------------------


def sign_up(db: Session, email: str, password: str) -> User:
    """Create an unverified account and queue the verification email.

    Signing up again with the same email and password, before verifying, sends a new email.
    This helps someone whose first email was lost or has expired.
    """
    existing = repository.find_user_by_email(db, email)
    if existing:
        is_their_password = security.verify_password(password, existing.password_hash)
        if existing.verified_at or not is_their_password:
            raise _email_taken()
        user = existing
    else:
        user = User(email_norm=email, password_hash=security.hash_password(password))
        db.add(user)
        # Two sign-ups can arrive together. The unique rule on email_norm lets only one win.
        flush_or_raise(db, {"uq_users_email_norm": _email_taken()})

    # The task holds only the user's ID. The worker creates the secret token when it sends
    # the email, so the readable token is never stored in our database.
    outbox.add_email_task(db, Topic.SEND_VERIFICATION_EMAIL, user.id)
    db.commit()
    outbox.wake_worker()
    return user


def verify_email(db: Session, token: str) -> None:
    """Mark the email address as verified. Each token works once."""
    user = _use_emailed_token(db, token, TokenPurpose.VERIFY_EMAIL)
    user.verified_at = user.verified_at or clock.now()
    audit.record(
        db,
        AuditAction.EMAIL_VERIFIED,
        entity_type="user",
        entity_id=user.id,
        actor_id=user.id,
    )
    db.commit()


# ---------------------------------------------------------------------------
# Login, refresh and logout
# ---------------------------------------------------------------------------


def log_in(db: Session, email: str, password: str) -> LoginTokens:
    """Check the password and start a new session."""
    user = repository.find_user_by_email(db, email)
    password_is_correct = security.verify_password(password, user.password_hash if user else None)

    # One message for every reason. Saying "wrong password" would confirm that the email exists.
    invalid_login = UnauthorizedError("INVALID_LOGIN", "The email or password is incorrect.")
    if not user or not password_is_correct:
        raise invalid_login

    # Checking a password is slow on purpose, so we lock only after it. If the password was
    # reset in the meantime, the old one must not start a new session.
    checked_hash = user.password_hash
    user = repository.lock_user(db, user.id)
    if user.password_hash != checked_hash or user.status != UserStatus.ACTIVE:
        raise invalid_login

    expires_at = clock.now() + timedelta(days=get_settings().refresh_session_days)
    tokens = _create_session_tokens(db, user.id, family_id=uuid.uuid4(), expires_at=expires_at)
    db.commit()
    return tokens


def refresh_login(db: Session, refresh_token: str) -> LoginTokens:
    """Exchange a refresh token for new tokens. Each refresh token works once.

    If a used token appears again, two people have it: the real user and perhaps a thief. We
    cannot tell them apart, so the whole login ends and the real user signs in again.
    """
    token_hash = security.hash_token(refresh_token)
    user_id = repository.find_user_id_of_refresh_token(db, token_hash)
    if user_id is None:
        raise _session_ended()
    user = repository.lock_user(db, user_id)
    session = repository.lock_refresh_session(db, token_hash)

    now = clock.now()
    if session.revoked_at:
        repository.revoke_family(db, session.family_id, now)
        audit.record(
            db,
            AuditAction.REUSED_REFRESH_TOKEN,
            entity_type="session",
            entity_id=session.family_id,
            actor_id=session.user_id,
        )
        # Commit before raising. Otherwise the error would undo the protection above.
        db.commit()
        raise _session_ended()

    if session.expires_at <= now or user.status != UserStatus.ACTIVE:
        raise _session_ended()

    session.revoked_at = now
    # Keep the first expiry date, so a login ends after seven days however often it refreshes.
    tokens = _create_session_tokens(db, user.id, session.family_id, session.expires_at)
    db.commit()
    return tokens


def log_out(db: Session, user_id: uuid.UUID, session_id: uuid.UUID) -> None:
    """End this login. Its access token also stops working at once (see `authenticate`)."""
    repository.lock_user(db, user_id)
    repository.revoke_family(db, session_id, clock.now())
    db.commit()


def authenticate(db: Session, access_token: str) -> SignedInUser:
    """Find out who sent a request.

    A valid signature is not enough. We also check that the login was not ended and that the
    account is still active, so logging out does not have to wait for the token to expire.
    """
    data = security.read_access_token(access_token)
    if data and repository.is_session_active(db, data.user_id, data.session_id, clock.now()):
        user = db.get(User, data.user_id)
        if user and user.status == UserStatus.ACTIVE:
            return SignedInUser(user, data.session_id)
    raise UnauthorizedError("NOT_SIGNED_IN", "Please sign in to continue.")


# ---------------------------------------------------------------------------
# Forgotten password
# ---------------------------------------------------------------------------


def request_password_reset(db: Session, email: str) -> None:
    """Queue a reset email if the account exists. The caller never learns whether it does."""
    user = repository.find_user_by_email(db, email)
    if user and user.status == UserStatus.ACTIVE:
        outbox.add_email_task(db, Topic.SEND_PASSWORD_RESET_EMAIL, user.id)
        db.commit()
    # Done in both cases, so that the response time does not reveal the answer either.
    outbox.wake_worker()


def reset_password(db: Session, token: str, new_password: str) -> None:
    """Set a new password and sign the person out everywhere."""
    user = _use_emailed_token(db, token, TokenPurpose.RESET_PASSWORD)
    now = clock.now()
    user.password_hash = security.hash_password(new_password)
    repository.mark_tokens_used(db, user.id, TokenPurpose.RESET_PASSWORD, now)
    # If someone stole the old password, this removes their access too.
    repository.revoke_all_sessions(db, user.id, now)
    audit.record(
        db,
        AuditAction.PASSWORD_RESET,
        entity_type="user",
        entity_id=user.id,
        actor_id=user.id,
    )
    db.commit()


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def create_emailed_token(
    db: Session, user_id: uuid.UUID, purpose: TokenPurpose, lifetime: timedelta
) -> str:
    """Save the hash of a new one-time token and return the readable token for the email."""
    token = security.create_random_token()
    db.add(
        UserToken(
            user_id=user_id,
            purpose=purpose,
            token_hash=security.hash_token(token),
            expires_at=clock.now() + lifetime,
        )
    )
    return token


def _use_emailed_token(db: Session, token: str, purpose: TokenPurpose) -> User:
    """Mark a token as used and return its owner, or refuse it."""
    invalid_token = BadRequestError("INVALID_TOKEN", "This token is not valid or has expired.")
    token_hash = security.hash_token(token)
    user_id = repository.find_user_id_of_token(db, token_hash)
    if user_id is None:
        raise invalid_token
    user = repository.lock_user(db, user_id)
    row = repository.lock_user_token(db, token_hash)

    is_usable = (
        # A reset token cannot verify an email address, and the other way round.
        row.purpose == purpose and row.used_at is None and row.expires_at > clock.now()
    )
    if not is_usable or user.status != UserStatus.ACTIVE:
        raise invalid_token
    row.used_at = clock.now()
    return user


def _create_session_tokens(
    db: Session, user_id: uuid.UUID, family_id: uuid.UUID, expires_at: datetime
) -> LoginTokens:
    refresh_token = security.create_random_token()
    db.add(
        RefreshSession(
            user_id=user_id,
            family_id=family_id,
            token_hash=security.hash_token(refresh_token),
            expires_at=expires_at,
        )
    )
    return LoginTokens(
        access_token=security.create_access_token(user_id, session_id=family_id),
        refresh_token=refresh_token,
        expires_in=get_settings().access_token_minutes * 60,
    )


def _email_taken() -> ConflictError:
    return ConflictError("EMAIL_ALREADY_REGISTERED", "An account with this email already exists.")


def _session_ended() -> UnauthorizedError:
    return UnauthorizedError("SESSION_ENDED", "Your session has ended. Please sign in again.")
