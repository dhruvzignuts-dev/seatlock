"""Application settings, read from environment variables or the .env file.

Keeping settings in one typed class means a missing or wrong value stops the
application at startup with a clear message, not later in front of a user.
"""

from functools import lru_cache
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    # "extra=ignore" because .env also holds values only Docker needs, like POSTGRES_USER.
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    environment: Literal["local", "test", "staging", "production"] = "local"
    log_level: str = "INFO"

    database_url: str
    redis_url: str

    # A short secret could be guessed, which would let an attacker create their own logins.
    jwt_secret: str = Field(min_length=32)
    access_token_minutes: int = Field(default=15, gt=0)
    refresh_session_days: int = Field(default=7, gt=0)

    verification_token_hours: int = Field(default=24, gt=0)
    password_reset_token_minutes: int = Field(default=30, gt=0)
    invitation_days: int = Field(default=7, gt=0)

    smtp_host: str = "localhost"
    smtp_port: int = 1025
    mail_from: str = "no-reply@seatlock.example.com"

    cors_origins: list[str] = []


@lru_cache
def get_settings() -> Settings:
    """Read the settings once and reuse them."""
    return Settings()
