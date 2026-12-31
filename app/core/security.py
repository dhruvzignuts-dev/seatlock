"""Passwords, random tokens and JWT access tokens.

There are three kinds of secret, and each is protected differently:

* Password: chosen by a person, so it may be weak. Stored as a slow Argon2id hash, which
  makes guessing expensive.
* Random token (refresh token, emailed token): 256 random bits, impossible to guess. A fast
  SHA-256 hash is enough, and it lets us find the row by its hash.
* Access token (JWT): never stored. It is signed, so we can detect any change to it.
"""

import hashlib
import secrets
import uuid
from dataclasses import dataclass
from datetime import timedelta

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError

from app.core import clock
from app.core.config import get_settings

JWT_ALGORITHM = "HS256"
JWT_ISSUER = "seatlock"

_password_hasher = PasswordHasher()  # The library's defaults are Argon2id with safe settings.

# Used when the email is unknown, so that login takes the same time either way.
# Otherwise a fast "no" would reveal that an address is not registered.
_HASH_OF_NO_ONES_PASSWORD = _password_hasher.hash(secrets.token_urlsafe(32))


def hash_password(password: str) -> str:
    return _password_hasher.hash(password)


def verify_password(password: str, password_hash: str | None) -> bool:
    """Check a password. Pass None as the hash when the account does not exist."""
    try:
        _password_hasher.verify(password_hash or _HASH_OF_NO_ONES_PASSWORD, password)
    except (VerificationError, InvalidHashError):
        return False
    return password_hash is not None


def create_random_token() -> str:
    """Create a secret for a refresh token or an emailed link."""
    return secrets.token_urlsafe(32)


def hash_token(token: str) -> str:
    """Hash a random token. Only this hash is stored in the database."""
    return hashlib.sha256(token.encode()).hexdigest()


@dataclass(frozen=True)
class AccessTokenData:
    """What a valid access token tells us."""

    user_id: uuid.UUID
    session_id: uuid.UUID


def create_access_token(user_id: uuid.UUID, session_id: uuid.UUID) -> str:
    """Create the short-lived JWT sent with every request.

    Roles are deliberately not included. They are read from the database on each request,
    so removing someone's role works immediately and not after the token expires.
    """
    issued_at = clock.now()
    expires_at = issued_at + timedelta(minutes=get_settings().access_token_minutes)
    claims = {
        "iss": JWT_ISSUER,
        "sub": str(user_id),
        "sid": str(session_id),
        "iat": int(issued_at.timestamp()),
        "exp": int(expires_at.timestamp()),
    }
    return jwt.encode(claims, get_settings().jwt_secret, algorithm=JWT_ALGORITHM)


def read_access_token(token: str) -> AccessTokenData | None:
    """Return the token's data, or None if it is changed, expired or not ours."""
    try:
        claims = jwt.decode(
            token,
            get_settings().jwt_secret,
            # Fixing the algorithm stops an attacker from choosing a weaker one.
            algorithms=[JWT_ALGORITHM],
            issuer=JWT_ISSUER,
            # We check the expiry ourselves below, so that it follows our own clock.
            options={
                "require": ["iss", "sub", "sid", "iat", "exp"],
                "verify_exp": False,
                "verify_iat": False,
            },
        )
        if int(claims["exp"]) <= clock.now().timestamp():
            return None
        return AccessTokenData(uuid.UUID(claims["sub"]), uuid.UUID(claims["sid"]))
    except (jwt.InvalidTokenError, ValueError, TypeError, AttributeError):
        return None
