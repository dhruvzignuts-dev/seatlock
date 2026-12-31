"""Connects each outbox topic to the function that does the work."""

from app.modules.accounts import emails as account_emails
from app.modules.jobs.outbox import Handler, Topic
from app.modules.organizations import emails as organization_emails

HANDLERS: dict[str, Handler] = {
    Topic.SEND_VERIFICATION_EMAIL: account_emails.send_verification_email,
    Topic.SEND_PASSWORD_RESET_EMAIL: account_emails.send_password_reset_email,
    Topic.SEND_INVITATION_EMAIL: organization_emails.send_invitation_email,
}
