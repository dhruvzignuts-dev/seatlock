"""Add sample data, so you can try the API without creating everything by hand.

    make seed

Creates an admin, a team with every role, a buyer, one published event and one draft. All
accounts share the password stored as SEED_PASSWORD in your .env file.
"""

import os
import sys
from datetime import timedelta

import app.models  # noqa: F401 - makes every table known to SQLAlchemy
from app.core import clock, security
from app.core.config import get_settings
from app.core.database import SessionLocal
from app.modules.accounts import repository as accounts_repository
from app.modules.accounts.models import PlatformRole, User
from app.modules.events import service as events
from app.modules.events.schemas import CreateEventRequest, CreateTicketTypeRequest
from app.modules.organizations import service as organizations
from app.modules.organizations.models import (
    OrganizationMember,
    OrganizationRole,
    OrganizationStatus,
)


def main() -> None:
    if get_settings().environment != "local":
        sys.exit("Sample data is allowed only when ENVIRONMENT=local.")
    password = os.environ.get("SEED_PASSWORD")
    if not password:
        sys.exit("SEED_PASSWORD is missing. Run this command with `make seed`.")

    with SessionLocal() as db:
        if accounts_repository.find_user_by_email(db, "admin@example.com"):
            print("Sample data already exists, so nothing was changed.")
            return

        password_hash = security.hash_password(password)

        def add_user(name: str, platform_role: PlatformRole = PlatformRole.USER) -> User:
            user = User(
                email_norm=f"{name}@example.com",
                password_hash=password_hash,
                platform_role=platform_role,
                verified_at=clock.now(),
            )
            db.add(user)
            return user

        admin = add_user("admin", PlatformRole.ADMIN)
        owner = add_user("owner")
        add_user("buyer")
        team = {
            add_user("manager"): OrganizationRole.MANAGER,
            add_user("finance"): OrganizationRole.FINANCE,
            add_user("gate"): OrganizationRole.GATE_STAFF,
        }
        db.flush()

        # From here we use the real services, so sample data follows the real rules.
        organization = organizations.create_organization(db, owner, "Campus Live")
        organizations.change_organization_status(
            db, admin, organization.id, OrganizationStatus.ACTIVE, reason="Sample data"
        )
        members = {
            role: OrganizationMember(organization_id=organization.id, user_id=user.id, role=role)
            for user, role in team.items()
        }
        db.add_all(members.values())
        db.commit()

        now = clock.now()
        for name in ("Spring Concert", "Autumn Concert (draft)"):
            event, _ = events.create_event(
                db,
                owner,
                organization.id,
                CreateEventRequest(
                    name=name,
                    venue="Main Auditorium, Ahmedabad",
                    timezone="Asia/Kolkata",
                    sales_start=now,
                    sales_end=now + timedelta(days=59),
                    starts_at=now + timedelta(days=60),
                    ends_at=now + timedelta(days=60, hours=4),
                    max_per_buyer=4,
                ),
            )
            for ticket_name, price_minor, total_qty in (
                ("Standard", 50000, 400),
                ("VIP", 150000, 100),
            ):
                body = CreateTicketTypeRequest(
                    name=ticket_name, price_minor=price_minor, total_qty=total_qty
                )
                events.create_ticket_type(db, owner, event.id, body)
            if name == "Spring Concert":
                events.publish_event(db, owner, event.id)
                gate_member = members[OrganizationRole.GATE_STAFF]
                events.assign_staff(db, owner, event.id, gate_member.id)

    print("Sample data created. Sign in as admin, owner, manager, finance, gate or buyer")
    print("@example.com, with the SEED_PASSWORD from your .env file.")


if __name__ == "__main__":
    main()
