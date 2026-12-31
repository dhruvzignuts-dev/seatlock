"""Send email. Locally, Mailpit receives every message at http://localhost:8025."""

import smtplib
from email.message import EmailMessage

from app.core.config import get_settings


def send_email(to: str, subject: str, body: str) -> None:
    """Send one plain-text email. Raises an error if the mail server refuses it.

    Never call this while a database transaction is open: a slow mail server would keep
    rows locked and block other users. Commit first, then send.
    """
    settings = get_settings()
    message = EmailMessage()
    message["From"] = settings.mail_from
    message["To"] = to
    message["Subject"] = subject
    message.set_content(body)

    with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=10) as server:
        server.send_message(message)
