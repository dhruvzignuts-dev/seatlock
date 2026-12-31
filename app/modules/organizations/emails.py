"""Emails about teams. The worker calls these functions, not the API."""

import uuid

from app.core import clock, mailer, security
from app.core.database import SessionLocal
from app.modules.organizations import repository
from app.modules.organizations.models import InvitationStatus, Organization


def send_invitation_email(invitation_id: uuid.UUID) -> None:
    """Create the invitation token, save its hash and send it.

    If the task runs twice, only the token in the newest email works.
    """
    with SessionLocal() as db:
        invitation = repository.lock_invitation(db, invitation_id)
        if (
            invitation is None
            or invitation.status != InvitationStatus.OPEN
            or invitation.expires_at <= clock.now()
        ):
            return  # Accepted, replaced or expired in the meantime.
        organization = db.get_one(Organization, invitation.organization_id)
        token = security.create_random_token()
        invitation.token_hash = security.hash_token(token)
        db.commit()

    mailer.send_email(
        to=invitation.email_norm,
        subject=f"Join {organization.name} on SeatLock",
        body=(
            f"You are invited to join {organization.name} as {invitation.role}.\n\n"
            f"Your invitation token is:\n\n{token}\n\n"
            "Sign up or sign in with this email address, verify it, and then send the token\n"
            "to POST /api/v1/invitations/accept.\n\n"
            f"It works once and expires on {invitation.expires_at:%d %B %Y}.\n\n"
            "If you do not know this team, you can ignore this email."
        ),
    )
