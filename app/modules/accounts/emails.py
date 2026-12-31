"""Emails about accounts. The worker calls these functions, not the API.

Each function creates the token, commits, and only then sends the email. If the task runs
twice, the person simply gets a second email with another working token.
"""

import uuid
from datetime import timedelta

from app.core import mailer
from app.core.config import get_settings
from app.core.database import SessionLocal
from app.modules.accounts import service
from app.modules.accounts.models import TokenPurpose, User, UserStatus


def send_verification_email(user_id: uuid.UUID) -> None:
    hours = get_settings().verification_token_hours
    with SessionLocal() as db:
        user = db.get(User, user_id)
        if user is None or user.verified_at or user.status != UserStatus.ACTIVE:
            return  # Nothing to do any more, so the task counts as finished.
        token = service.create_emailed_token(
            db, user.id, TokenPurpose.VERIFY_EMAIL, timedelta(hours=hours)
        )
        db.commit()

    mailer.send_email(
        to=user.email_norm,
        subject="Verify your SeatLock email",
        body=(
            "Welcome to SeatLock.\n\n"
            f"Your verification token is:\n\n{token}\n\n"
            "Send it to POST /api/v1/auth/verify-email.\n"
            f"It works once and expires in {hours} hours.\n\n"
            "If you did not sign up, you can ignore this email."
        ),
    )


def send_password_reset_email(user_id: uuid.UUID) -> None:
    minutes = get_settings().password_reset_token_minutes
    with SessionLocal() as db:
        user = db.get(User, user_id)
        if user is None or user.status != UserStatus.ACTIVE:
            return
        token = service.create_emailed_token(
            db, user.id, TokenPurpose.RESET_PASSWORD, timedelta(minutes=minutes)
        )
        db.commit()

    mailer.send_email(
        to=user.email_norm,
        subject="Reset your SeatLock password",
        body=(
            f"Your password reset token is:\n\n{token}\n\n"
            "Send it with your new password to POST /api/v1/auth/reset-password.\n"
            f"It works once and expires in {minutes} minutes.\n\n"
            "If you did not ask for this, ignore this email. Your password has not changed."
        ),
    )
