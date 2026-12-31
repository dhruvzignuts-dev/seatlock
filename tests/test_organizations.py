"""Organizer applications, invitations, members and platform approval."""

import uuid
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.modules.accounts.models import PlatformRole, User
from app.modules.audit.models import AuditLog
from app.modules.events.models import EventStaff
from app.modules.organizations.models import (
    OrganizationMember,
    OrganizationRole,
    OrganizationStatus,
)
from tests.conftest import Email, FakeClock
from tests.world import Person, World

RunWorker = Callable[[], int]


def invite(owner: Person, organization_id: uuid.UUID, email: str, role: str = "MANAGER") -> str:
    path = f"/organizations/{organization_id}/invitations"
    response = owner.post(path, {"email": email, "role": role})
    assert response.status_code == 201, response.text
    return response.json()["id"]


# ---- Organizations and approval ----


def test_new_organization_is_pending_and_has_an_owner(world: World) -> None:
    person = world.person("asha")
    created = person.post("/organizations", {"name": "  Campus Live "})
    assert created.status_code == 201
    assert created.json()["name"] == "Campus Live"
    assert created.json()["status"] == "PENDING"
    membership = person.get("/auth/me").json()["memberships"][0]
    assert membership["role"] == "OWNER"
    assert membership["organization_id"] == created.json()["id"]


def test_unverified_user_cannot_create_an_organization(world: World) -> None:
    response = world.person("asha", verified=False).post("/organizations", {"name": "Team"})
    assert response.status_code == 403
    assert response.json()["code"] == "EMAIL_NOT_VERIFIED"


@pytest.mark.parametrize(
    ("old", "new", "expected"),
    [
        ("PENDING", "ACTIVE", 200),
        ("ACTIVE", "SUSPENDED", 200),
        ("SUSPENDED", "ACTIVE", 200),
        ("PENDING", "SUSPENDED", 409),
        ("ACTIVE", "PENDING", 409),
        ("ACTIVE", "ACTIVE", 409),
    ],
)
def test_admin_status_changes(world: World, db: Session, old: str, new: str, expected: int) -> None:
    admin = world.person("admin", platform_role=PlatformRole.ADMIN)
    organization = world.organization(world.person("owner"), status=OrganizationStatus(old))
    response = admin.patch(
        f"/admin/organizations/{organization.id}", {"status": new, "reason": "Checked documents"}
    )
    assert response.status_code == expected
    if expected == 200:
        entry = db.scalars(select(AuditLog)).one()
        assert entry.actor_id == admin.user.id
        assert entry.details == {"from": old, "to": new, "reason": "Checked documents"}
        assert entry.request_id == response.headers["X-Request-ID"]


def test_admin_can_list_waiting_applications(world: World) -> None:
    admin = world.person("admin", platform_role=PlatformRole.ADMIN)
    owner = world.person("owner")
    world.organization(owner, "Waiting Team", OrganizationStatus.PENDING)
    world.organization(owner, "Approved Team")
    items = admin.get("/admin/organizations?status=PENDING").json()["items"]
    assert [item["name"] for item in items] == ["Waiting Team"]
    assert items[0]["created_by_email"] == "owner@example.com"


def test_suspension_blocks_the_team_until_reactivated(world: World) -> None:
    admin = world.person("admin", platform_role=PlatformRole.ADMIN)
    owner = world.person("owner")
    organization = world.organization(owner)
    event = world.published_event(organization)
    admin_path = f"/admin/organizations/{organization.id}"

    admin.patch(admin_path, {"status": "SUSPENDED", "reason": "Complaint"})
    blocked = owner.patch(f"/events/{event.id}", {"name": "New name"})
    assert blocked.status_code == 403
    assert blocked.json()["code"] == "ORGANIZATION_SUSPENDED"

    admin.patch(admin_path, {"status": "ACTIVE", "reason": "Resolved"})
    assert owner.patch(f"/events/{event.id}", {"name": "New name"}).status_code == 200


# ---- Invitations ----


def test_invited_person_joins_with_the_chosen_role(
    world: World, run_worker: RunWorker, mailbox: list[Email]
) -> None:
    owner, guest = world.person("owner"), world.person("guest")
    organization = world.organization(owner)
    invite(owner, organization.id, " Guest@Example.com ", "FINANCE")
    run_worker()
    assert mailbox[0].to == "guest@example.com"

    joined = guest.post("/invitations/accept", {"token": mailbox[0].token})
    assert joined.status_code == 200
    assert joined.json()["role"] == "FINANCE"
    assert guest.post("/invitations/accept", {"token": mailbox[0].token}).status_code == 400


def test_invitation_response_does_not_contain_the_token(
    world: World, run_worker: RunWorker, mailbox: list[Email]
) -> None:
    owner = world.person("owner")
    organization = world.organization(owner)
    invite(owner, organization.id, "guest@example.com")
    run_worker()
    listed = owner.get(f"/organizations/{organization.id}/invitations")
    assert mailbox[0].token not in listed.text
    assert "token" not in listed.text


def test_only_the_invited_verified_email_can_accept(
    world: World, run_worker: RunWorker, mailbox: list[Email]
) -> None:
    owner = world.person("owner")
    thief = world.person("thief")
    unverified = world.person("guest", verified=False)
    invite(owner, world.organization(owner).id, "guest@example.com")
    run_worker()
    body = {"token": mailbox[0].token}
    assert thief.post("/invitations/accept", body).json()["code"] == "INVALID_INVITATION"
    assert unverified.post("/invitations/accept", body).json()["code"] == "EMAIL_NOT_VERIFIED"


def test_invitation_expires(
    world: World, run_worker: RunWorker, mailbox: list[Email], fake_clock: FakeClock
) -> None:
    owner = world.person("owner")
    invite(owner, world.organization(owner).id, "guest@example.com")
    run_worker()
    fake_clock.move_forward(days=7)
    guest = world.person("guest")
    assert guest.post("/invitations/accept", {"token": mailbox[0].token}).status_code == 400


def test_new_invitation_replaces_the_old_one(
    world: World, run_worker: RunWorker, mailbox: list[Email]
) -> None:
    owner, guest = world.person("owner"), world.person("guest")
    organization = world.organization(owner)
    invite(owner, organization.id, "guest@example.com", "MANAGER")
    run_worker()
    invite(owner, organization.id, "guest@example.com", "GATE_STAFF")
    run_worker()
    assert guest.post("/invitations/accept", {"token": mailbox[0].token}).status_code == 400
    accepted = guest.post("/invitations/accept", {"token": mailbox[1].token})
    assert accepted.json()["role"] == "GATE_STAFF"


def test_invitation_cannot_give_a_platform_role(world: World) -> None:
    owner = world.person("owner")
    path = f"/organizations/{world.organization(owner).id}/invitations"
    for role in ("ADMIN", "SUPPORT"):
        body = {"email": "guest@example.com", "role": role}
        assert owner.post(path, body).status_code == 422


def test_current_member_cannot_be_invited_again(world: World) -> None:
    owner = world.person("owner")
    path = f"/organizations/{world.organization(owner).id}/invitations"
    response = owner.post(path, {"email": "owner@example.com", "role": "FINANCE"})
    assert response.json()["code"] == "ALREADY_A_MEMBER"


def test_two_invitations_at_once_leave_one_open(world: World) -> None:
    owner = world.person("owner")
    organization = world.organization(owner)
    with ThreadPoolExecutor(4) as pool:
        list(
            pool.map(
                lambda _: invite(owner, organization.id, "guest@example.com"),
                range(4),
            )
        )
    items = owner.get(f"/organizations/{organization.id}/invitations").json()["items"]
    assert sorted(item["status"] for item in items) == ["OPEN"] + ["REPLACED"] * 3


# ---- Members ----


def test_leaving_one_organization_keeps_the_other(
    world: World, run_worker: RunWorker, mailbox: list[Email]
) -> None:
    """Scenario 14: a staff member changes organizers."""
    first_owner, second_owner = world.person("first"), world.person("second")
    asha = world.person("asha")
    first = world.organization(first_owner, "First Team")
    second = world.organization(second_owner, "Second Team")
    invite(first_owner, first.id, "asha@example.com")
    run_worker()
    first_token = mailbox[0].token
    member_id = asha.post("/invitations/accept", {"token": first_token}).json()["member_id"]
    world.member(second, asha, OrganizationRole.MANAGER)
    assert asha.get(f"/organizations/{first.id}/events").status_code == 200

    removed = first_owner.delete(f"/organizations/{first.id}/members/{member_id}")
    assert removed.status_code == 204
    # The same access token loses the first team immediately and keeps the second one.
    assert asha.get(f"/organizations/{first.id}/events").status_code == 404
    assert asha.get(f"/organizations/{second.id}/events").status_code == 200
    # The old invitation cannot be used to come back.
    assert asha.post("/invitations/accept", {"token": first_token}).status_code == 400


def test_former_member_can_return_with_a_new_role(
    world: World, db: Session, run_worker: RunWorker, mailbox: list[Email]
) -> None:
    owner, guest = world.person("owner"), world.person("guest")
    organization = world.organization(owner)
    member = world.member(organization, guest, OrganizationRole.MANAGER)
    owner.delete(f"/organizations/{organization.id}/members/{member.id}")
    invite(owner, organization.id, "guest@example.com", "GATE_STAFF")
    run_worker()
    joined = guest.post("/invitations/accept", {"token": mailbox[0].token}).json()
    assert joined["member_id"] == str(member.id)
    assert joined["role"] == "GATE_STAFF"


def test_last_owner_cannot_leave_or_change_role(world: World) -> None:
    owner = world.person("owner")
    organization = world.organization(owner)
    member_id = owner.get("/auth/me").json()["memberships"][0]["member_id"]
    path = f"/organizations/{organization.id}/members/{member_id}"
    assert owner.delete(path).json()["code"] == "LAST_OWNER"
    assert owner.patch(path, {"role": "MANAGER"}).json()["code"] == "LAST_OWNER"


def test_two_owners_cannot_remove_each_other_at_once(world: World, db: Session) -> None:
    for number in range(5):
        first, second = world.person(f"first{number}"), world.person(f"second{number}")
        organization = world.organization(first)
        second_member = world.member(organization, second, OrganizationRole.OWNER)
        first_member_id = first.get("/auth/me").json()["memberships"][0]["member_id"]
        path = f"/organizations/{organization.id}/members"
        with ThreadPoolExecutor(2) as pool:
            one = pool.submit(first.delete, f"{path}/{second_member.id}")
            two = pool.submit(second.delete, f"{path}/{first_member_id}")
        assert sorted([one.result().status_code, two.result().status_code]) == [204, 404]


@pytest.mark.parametrize("action", ["remove", "change role"])
def test_gate_assignments_end_when_a_member_leaves_the_gate(
    world: World, db: Session, action: str
) -> None:
    owner, guard = world.person("owner"), world.person("guard")
    organization = world.organization(owner)
    member = world.member(organization, guard, OrganizationRole.GATE_STAFF)
    event = world.event(organization)
    owner.post(f"/events/{event.id}/staff", {"member_id": str(member.id)})

    path = f"/organizations/{organization.id}/members/{member.id}"
    if action == "remove":
        owner.delete(path)
    else:
        owner.patch(path, {"role": "FINANCE"})
    assert db.scalars(select(EventStaff)).one().revoked_at is not None


def test_member_of_another_organization_is_not_found(world: World, db: Session) -> None:
    owner, other = world.person("owner"), world.person("other")
    organization = world.organization(owner)
    other_organization = world.organization(other, "Other Team")
    other_member = db.scalars(
        select(OrganizationMember).where(
            OrganizationMember.organization_id == other_organization.id
        )
    ).one()
    path = f"/organizations/{organization.id}/members/{other_member.id}"
    assert owner.delete(path).status_code == 404
    assert owner.patch(path, {"role": "FINANCE"}).status_code == 404


def test_members_are_listed_page_by_page(world: World, client: TestClient, db: Session) -> None:
    owner = world.person("owner")
    organization = world.organization(owner)
    for number in range(4):
        person = world.person(f"member{number}")
        world.member(organization, person, OrganizationRole.FINANCE)

    emails, cursor, pages = [], "", 0
    while cursor is not None:
        query = f"?limit=2&cursor={cursor}" if cursor else "?limit=2"
        page = owner.get(f"/organizations/{organization.id}/members{query}").json()
        emails += [item["email"] for item in page["items"]]
        cursor, pages = page["next_cursor"], pages + 1
    assert pages == 3
    assert emails == sorted(db.scalars(select(User.email_norm)).all())


@pytest.mark.parametrize("cursor", ["abc", "bnVsbA==", "WzEsMl0=", "%F0%9F%8E%9F"])
def test_bad_cursor_is_refused(world: World, cursor: str) -> None:
    owner = world.person("owner")
    organization = world.organization(owner)
    response = owner.get(f"/organizations/{organization.id}/members?cursor={cursor}")
    assert response.status_code == 422
    assert response.json()["code"] == "INVALID_CURSOR"
