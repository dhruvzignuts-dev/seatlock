"""Database queries for accounts. No business rules here."""

import uuid
from datetime import datetime

from sqlalchemy import exists, select, update
from sqlalchemy.orm import Session

from app.modules.accounts.models import RefreshSession, TokenPurpose, User, UserToken


def find_user_by_email(db: Session, email: str) -> User | None:
    return db.scalar(select(User).where(User.email_norm == email))


def lock_user(db: Session, user_id: uuid.UUID) -> User:
    """Lock one account, so that login, refresh, logout and password reset take turns.

    Without this, a refresh running at the same moment as a password reset could create a
    new session that the reset does not see and therefore does not end.
    """
    return db.scalars(
        select(User)
        .where(User.id == user_id)
        .with_for_update(key_share=True)
        .execution_options(populate_existing=True)
    ).one()


def find_user_id_of_token(db: Session, token_hash: str) -> uuid.UUID | None:
    return db.scalar(select(UserToken.user_id).where(UserToken.token_hash == token_hash))


def find_user_id_of_refresh_token(db: Session, token_hash: str) -> uuid.UUID | None:
    return db.scalar(select(RefreshSession.user_id).where(RefreshSession.token_hash == token_hash))


def lock_user_token(db: Session, token_hash: str) -> UserToken:
    """Find an emailed token and lock it, so two requests cannot both use it."""
    return db.scalars(
        select(UserToken).where(UserToken.token_hash == token_hash).with_for_update()
    ).one()


def mark_tokens_used(
    db: Session, user_id: uuid.UUID, purpose: TokenPurpose, used_at: datetime
) -> None:
    """Cancel every unused token of one kind, not only the one just used."""
    db.execute(
        update(UserToken)
        .where(
            UserToken.user_id == user_id,
            UserToken.purpose == purpose,
            UserToken.used_at.is_(None),
        )
        .values(used_at=used_at)
    )


def lock_refresh_session(db: Session, token_hash: str) -> RefreshSession:
    return db.scalars(
        select(RefreshSession).where(RefreshSession.token_hash == token_hash).with_for_update()
    ).one()


def is_session_active(db: Session, user_id: uuid.UUID, family_id: uuid.UUID, now: datetime) -> bool:
    """A login is active while its family has one refresh token that is not revoked or expired."""
    query = select(
        exists().where(
            RefreshSession.family_id == family_id,
            RefreshSession.user_id == user_id,
            RefreshSession.revoked_at.is_(None),
            RefreshSession.expires_at > now,
        )
    )
    return bool(db.scalar(query))


def revoke_family(db: Session, family_id: uuid.UUID, now: datetime) -> None:
    """End one login."""
    db.execute(
        update(RefreshSession)
        .where(RefreshSession.family_id == family_id, RefreshSession.revoked_at.is_(None))
        .values(revoked_at=now)
    )


def revoke_all_sessions(db: Session, user_id: uuid.UUID, now: datetime) -> None:
    """End every login of one person, on all devices."""
    db.execute(
        update(RefreshSession)
        .where(RefreshSession.user_id == user_id, RefreshSession.revoked_at.is_(None))
        .values(revoked_at=now)
    )
