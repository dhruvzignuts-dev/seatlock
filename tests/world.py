"""Helpers that prepare test data in one line, so each test shows only what matters."""

import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from fastapi.testclient import TestClient
from httpx import Response
from sqlalchemy.orm import Session

from app.core import clock, security
from app.modules.accounts.models import PlatformRole, RefreshSession, User
from app.modules.events.models import Event, EventStatus, TicketType
from app.modules.orders.models import Order
from app.modules.organizations.models import (
    Organization,
    OrganizationMember,
    OrganizationRole,
    OrganizationStatus,
)

PASSWORD = "correct-horse-battery"
PASSWORD_HASH = security.hash_password(PASSWORD)  # Hashing is slow, so do it only once.


@dataclass
class Person:
    """A signed-in user who can call the API."""

    client: TestClient
    user: User
    token: str

    def send(self, method: str, path: str, body: Any = None) -> Response:
        headers = {"Authorization": f"Bearer {self.token}"}
        return self.client.request(method, path, json=body, headers=headers)

    def get(self, path: str) -> Response:
        return self.send("GET", path)

    def post(self, path: str, body: Any = None) -> Response:
        return self.send("POST", path, body)

    def patch(self, path: str, body: Any) -> Response:
        return self.send("PATCH", path, body)

    def delete(self, path: str) -> Response:
        return self.send("DELETE", path)


class World:
    def __init__(self, client: TestClient, db: Session) -> None:
        self.client = client
        self.db = db

    def _save[Row](self, row: Row) -> Row:
        self.db.add(row)
        self.db.commit()
        return row

    def person(
        self,
        name: str,
        *,
        verified: bool = True,
        platform_role: PlatformRole = PlatformRole.USER,
    ) -> Person:
        """A user with an open session. The email is <name>@example.com."""
        user = self._save(
            User(
                email_norm=f"{name}@example.com",
                password_hash=PASSWORD_HASH,
                verified_at=clock.now() if verified else None,
                platform_role=platform_role,
            )
        )
        session_id = uuid.uuid4()
        self._save(
            RefreshSession(
                user_id=user.id,
                family_id=session_id,
                token_hash=security.hash_token(str(session_id)),
                expires_at=clock.now() + timedelta(days=7),
            )
        )
        token = security.create_access_token(user.id, session_id)
        return Person(self.client, user, token)

    def organization(
        self,
        owner: Person,
        name: str = "Campus Live",
        status: OrganizationStatus = OrganizationStatus.ACTIVE,
    ) -> Organization:
        organization = self._save(Organization(created_by=owner.user.id, name=name, status=status))
        self.member(organization, owner, OrganizationRole.OWNER)
        return organization

    def member(
        self, organization: Organization, person: Person, role: OrganizationRole
    ) -> OrganizationMember:
        return self._save(
            OrganizationMember(organization_id=organization.id, user_id=person.user.id, role=role)
        )

    def event(self, organization: Organization, **changes: Any) -> Event:
        """A draft whose sales opened yesterday and whose show is in 30 days."""
        now = clock.now()
        values: dict[str, Any] = {
            "name": "Spring Concert",
            "venue": "Main Hall",
            "timezone": "Asia/Kolkata",
            "sales_start": now - timedelta(days=1),
            "sales_end": now + timedelta(days=29),
            "starts_at": now + timedelta(days=30),
            "ends_at": now + timedelta(days=30, hours=4),
            "max_per_buyer": 4,
        }
        return self._save(Event(organization_id=organization.id, **(values | changes)))

    def published_event(self, organization: Organization, **changes: Any) -> Event:
        return self.event(organization, status=EventStatus.PUBLISHED, **changes)

    def ticket_type(self, event: Event, **changes: Any) -> TicketType:
        values = {"name": "Standard", "price_minor": 50000, "total_qty": 10}
        return self._save(TicketType(event_id=event.id, **(values | changes)))

    def order(self, buyer: Person, event: Event, **changes: Any) -> Order:
        values = {"total_minor": 0, "hold_expires_at": clock.now() + timedelta(minutes=10)}
        return self._save(Order(buyer_id=buyer.user.id, event_id=event.id, **(values | changes)))


def event_body(**changes: Any) -> dict[str, Any]:
    """A valid request body for creating an event."""
    now = clock.now()

    def in_days(days: int) -> str:
        return (now + timedelta(days=days)).isoformat()

    return {
        "name": "Spring Concert",
        "venue": "Main Hall",
        "timezone": "Asia/Kolkata",
        "sales_start": in_days(1),
        "sales_end": in_days(29),
        "starts_at": in_days(30),
        "ends_at": in_days(31),
        "max_per_buyer": 4,
    } | changes


def same_moment(text: str, moment: datetime) -> bool:
    return datetime.fromisoformat(text) == moment
