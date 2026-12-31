"""Events, sales windows, ticket types and gate staff."""

import time
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.modules.audit.models import AuditLog
from app.modules.events import service
from app.modules.events.models import Event, EventStatus
from app.modules.orders.models import Order
from app.modules.organizations.models import (
    Organization,
    OrganizationRole,
    OrganizationStatus,
)
from tests.conftest import FakeClock
from tests.world import Person, World, event_body, same_moment


@pytest.fixture
def owner(world: World) -> Person:
    return world.person("owner")


@pytest.fixture
def organization(world: World, owner: Person) -> Organization:
    return world.organization(owner)


# ---- Creating and reading ----


def test_create_publish_and_find_an_event(
    client: TestClient, owner: Person, organization: Organization
) -> None:
    body = event_body(starts_at="2030-03-20T19:00:00+05:30", ends_at="2030-03-20T23:00:00+05:30")
    created = owner.post(f"/organizations/{organization.id}/events", body)
    assert created.status_code == 201, created.text
    event = created.json()
    assert event["status"] == "DRAFT"
    # The same moment is returned in UTC. The venue's time zone is kept for display.
    assert same_moment(event["starts_at"], datetime(2030, 3, 20, 13, 30, tzinfo=UTC))
    assert event["starts_at"].endswith("Z")
    assert event["timezone"] == "Asia/Kolkata"

    path = f"/events/{event['id']}"
    ticket = {"name": "Standard", "price_minor": 50000, "total_qty": 400}
    assert owner.post(f"{path}/ticket-types", ticket).status_code == 201
    assert client.get(path).status_code == 404  # Still private.
    assert owner.post(f"{path}/publish").json()["status"] == "PUBLISHED"

    listed = client.get("/events").json()["items"]
    assert [item["id"] for item in listed] == [event["id"]]
    assert listed[0]["organizer_name"] == "Campus Live"


def test_public_pages_hide_internal_fields(
    client: TestClient, world: World, owner: Person, organization: Organization
) -> None:
    event = world.published_event(organization)
    world.ticket_type(event, total_qty=10, reserved_qty=2, sold_qty=3)
    private_event = {"organization_id", "queue_enabled", "cancelled_at"}
    private_stock = {"total_qty", "reserved_qty", "sold_qty"}

    path = f"/events/{event.id}"
    assert not private_event & set(client.get(path).json())
    assert private_event <= set(owner.get(path).json())

    public = client.get(f"{path}/ticket-types").json()["items"][0]
    assert not private_stock & set(public)
    assert public["available_qty"] == 5
    assert private_stock <= set(owner.get(f"{path}/ticket-types").json()["items"][0])


def test_draft_is_visible_only_to_owner_and_manager(
    client: TestClient, world: World, owner: Person, organization: Organization
) -> None:
    manager, finance = world.person("manager"), world.person("finance")
    world.member(organization, manager, OrganizationRole.MANAGER)
    world.member(organization, finance, OrganizationRole.FINANCE)
    path = f"/events/{world.event(organization).id}"
    assert owner.get(path).status_code == 200
    assert manager.get(path).status_code == 200
    assert finance.get(path).status_code == 403
    assert world.person("stranger").get(path).status_code == 404
    assert client.get(path).status_code == 404


def test_suspended_and_finished_events_leave_the_public_list(
    client: TestClient, world: World, owner: Person, fake_clock: FakeClock
) -> None:
    suspended = world.organization(owner, "Suspended", OrganizationStatus.SUSPENDED)
    hidden = world.published_event(suspended)
    active = world.organization(owner)
    visible = world.published_event(active)

    assert [e["id"] for e in client.get("/events").json()["items"]] == [str(visible.id)]
    assert client.get(f"/events/{hidden.id}").status_code == 404
    fake_clock.set(visible.ends_at)
    assert client.get("/events").json()["items"] == []


def test_events_with_the_same_start_are_paged_without_gaps(
    client: TestClient, world: World, organization: Organization
) -> None:
    start = datetime(2035, 1, 1, 12, tzinfo=UTC)
    ids = {
        str(world.published_event(organization, starts_at=start, ends_at=start + timedelta(1)).id)
        for _ in range(5)
    }
    found, cursor = [], None
    while True:
        params = {"limit": 2} | ({"cursor": cursor} if cursor else {})
        page = client.get("/events", params=params).json()
        found += [item["id"] for item in page["items"]]
        cursor = page["next_cursor"]
        if cursor is None:
            break
    assert len(found) == 5
    assert set(found) == ids


@pytest.mark.parametrize(
    "changes",
    [
        {"timezone": "Mars/Base"},
        {"starts_at": "2030-01-01T19:00:00"},  # No offset, so the real moment is unknown.
        {"starts_at": "0001-01-01T00:00:00+14:00"},
        {"max_per_buyer": 0},
        {"max_per_buyer": True},
        {"max_per_buyer": 10**20},
        {"name": "   "},
        {"name": "bad\u0000name"},
        {"status": "PUBLISHED"},
    ],
)
def test_bad_event_is_refused(
    owner: Person, organization: Organization, changes: dict[str, object]
) -> None:
    response = owner.post(f"/organizations/{organization.id}/events", event_body(**changes))
    assert response.status_code == 422, response.text


def test_dates_must_be_in_order(owner: Person, organization: Organization) -> None:
    good = event_body()
    path = f"/organizations/{organization.id}/events"
    # Sales may end exactly when the event starts.
    assert owner.post(path, good | {"sales_end": good["starts_at"]}).status_code == 201
    for changes in (
        {"sales_end": good["sales_start"]},
        {"sales_end": good["ends_at"]},
        {"ends_at": good["starts_at"]},
    ):
        assert owner.post(path, good | changes).status_code == 422


# ---- Sales window ----


def test_sales_window_includes_the_start_and_excludes_the_end(
    client: TestClient, world: World, organization: Organization, fake_clock: FakeClock
) -> None:
    event = world.published_event(organization)
    one_moment = timedelta(microseconds=1)
    expected = {
        event.sales_start - one_moment: False,
        event.sales_start: True,
        event.sales_end - one_moment: True,
        event.sales_end: False,
    }
    for moment, is_on_sale in expected.items():
        fake_clock.set(moment)
        assert client.get(f"/events/{event.id}").json()["is_on_sale"] is is_on_sale


# ---- Publishing ----


def test_publishing_reports_every_problem(
    world: World, owner: Person, organization: Organization, fake_clock: FakeClock
) -> None:
    event = world.event(organization)
    world.ticket_type(event, status="PAUSED")
    fake_clock.set(event.sales_end)
    # The first owner's login has expired by now, so another owner signs in.
    second_owner = world.person("second-owner")
    world.member(organization, second_owner, OrganizationRole.OWNER)
    response = second_owner.post(f"/events/{event.id}/publish")
    assert response.status_code == 409
    assert response.json()["code"] == "EVENT_NOT_READY"
    assert len(response.json()["details"]) == 2


def test_unapproved_organization_can_prepare_but_not_publish(world: World, owner: Person) -> None:
    pending = world.organization(owner, "New Team", OrganizationStatus.PENDING)
    created = owner.post(f"/organizations/{pending.id}/events", event_body()).json()
    path = f"/events/{created['id']}"
    ticket = {"name": "Standard", "price_minor": 0, "total_qty": 5}
    assert owner.post(f"{path}/ticket-types", ticket).status_code == 201
    assert owner.post(f"{path}/publish").json()["code"] == "ORGANIZATION_NOT_APPROVED"


def test_event_is_published_once(
    world: World, owner: Person, organization: Organization, db: Session
) -> None:
    event = world.event(organization)
    world.ticket_type(event)
    with ThreadPoolExecutor(4) as pool:
        path = f"/events/{event.id}/publish"
        codes = list(pool.map(lambda _: owner.post(path).status_code, range(4)))
    assert sorted(codes) == [200, 409, 409, 409]
    actions = db.scalars(select(AuditLog.action)).all()
    assert actions == ["EVENT_PUBLISHED"]


# ---- Editing ----


def test_edit_a_draft_and_record_the_change(
    world: World, owner: Person, organization: Organization, db: Session
) -> None:
    event = world.event(organization)
    response = owner.patch(f"/events/{event.id}", {"venue": "Open Ground", "max_per_buyer": 2})
    assert response.json()["venue"] == "Open Ground"
    entry = db.scalars(select(AuditLog)).one()
    assert entry.details["max_per_buyer"] == {"from": 4, "to": 2}


@pytest.mark.parametrize("body", [{}, {"name": None}, {"status": "PUBLISHED"}])
def test_bad_edit_is_refused(
    world: World, owner: Person, organization: Organization, body: dict[str, object]
) -> None:
    path = f"/events/{world.event(organization).id}"
    assert owner.patch(path, body).status_code == 422


def test_changing_one_date_checks_it_against_the_others(
    world: World, owner: Person, organization: Organization, db: Session
) -> None:
    event = world.event(organization)
    too_late = (event.ends_at + timedelta(days=1)).isoformat()
    response = owner.patch(f"/events/{event.id}", {"starts_at": too_late})
    assert response.status_code == 422
    assert response.json()["code"] == "INVALID_DATES"
    db.expire_all()
    assert db.scalars(select(AuditLog)).all() == []


def test_rules_after_sales_start(world: World, owner: Person, organization: Organization) -> None:
    path = f"/events/{world.published_event(organization).id}"
    lower = owner.patch(path, {"max_per_buyer": 3})
    assert lower.json()["code"] == "BUYER_LIMIT_CANNOT_DECREASE"
    assert owner.patch(path, {"max_per_buyer": 5}).status_code == 200
    queue = owner.patch(path, {"queue_enabled": True})
    assert queue.json()["code"] == "SALES_ALREADY_STARTED"


def test_venue_and_schedule_are_frozen_after_the_first_order(
    world: World, owner: Person, organization: Organization
) -> None:
    event = world.published_event(organization)
    path = f"/events/{event.id}"
    assert owner.patch(path, {"venue": "Second Hall"}).status_code == 200
    world.order(world.person("buyer"), event, status="EXPIRED")

    for changes in (
        {"venue": "Third Hall"},
        {"ends_at": (event.ends_at + timedelta(hours=1)).isoformat()},
    ):
        assert owner.patch(path, changes).json()["code"] == "EVENT_HAS_ORDERS"
    # Sending the current value again is not a change, and the name can still be corrected.
    allowed = {"venue": "Second Hall", "name": "Spring Concert 2030"}
    assert owner.patch(path, allowed).status_code == 200


def test_first_order_and_venue_change_cannot_both_win(
    world: World, owner: Person, organization: Organization, db: Session
) -> None:
    """If the first order is being saved right now, the venue change must wait for it."""
    event = world.published_event(organization)
    buyer = world.person("buyer")
    # Do what checkout will do in step 4: lock the event, then add an order.
    db.execute(select(Event).where(Event.id == event.id).with_for_update(read=True))
    expires_at = event.sales_end
    db.add(
        Order(buyer_id=buyer.user.id, event_id=event.id, total_minor=0, hold_expires_at=expires_at)
    )
    db.flush()

    with ThreadPoolExecutor(1) as pool:
        change = pool.submit(owner.patch, f"/events/{event.id}", {"venue": "Second Hall"})
        time.sleep(0.5)  # Give the change time to reach the lock.
        assert not change.done()
        db.commit()
        assert change.result(timeout=5).json()["code"] == "EVENT_HAS_ORDERS"


def test_finished_event_cannot_change(
    world: World, owner: Person, organization: Organization
) -> None:
    now = datetime.now(UTC)
    event = world.published_event(
        organization,
        sales_start=now - timedelta(days=4),
        sales_end=now - timedelta(days=3),
        starts_at=now - timedelta(days=2),
        ends_at=now - timedelta(days=1),
    )
    response = owner.patch(f"/events/{event.id}", {"name": "New name"})
    assert response.json()["code"] == "EVENT_FINISHED"


def test_scheduler_completes_only_events_that_are_over(
    world: World, organization: Organization, db: Session, fake_clock: FakeClock
) -> None:
    over = world.published_event(organization)
    later = world.published_event(organization, ends_at=over.ends_at + timedelta(seconds=1))
    draft = world.event(organization)
    fake_clock.set(over.ends_at)
    service.complete_finished_events()
    db.expire_all()
    statuses = [db.get_one(Event, event.id).status for event in (over, later, draft)]
    assert statuses == [EventStatus.COMPLETED, EventStatus.PUBLISHED, EventStatus.DRAFT]


# ---- Ticket types ----


def test_capacity_cannot_go_below_held_and_sold(
    world: World, owner: Person, organization: Organization
) -> None:
    ticket_type = world.ticket_type(
        world.published_event(organization), total_qty=10, reserved_qty=2, sold_qty=3
    )
    path = f"/ticket-types/{ticket_type.id}"
    refused = owner.patch(path, {"total_qty": 4})
    assert refused.json()["code"] == "CAPACITY_TOO_LOW"
    assert refused.json()["details"] == {"minimum": 5}
    assert owner.patch(path, {"total_qty": 5}).json()["available_qty"] == 0


def test_pause_and_reprice_a_ticket_type(
    world: World, owner: Person, organization: Organization
) -> None:
    ticket_type = world.ticket_type(world.published_event(organization))
    changed = owner.patch(
        f"/ticket-types/{ticket_type.id}", {"status": "PAUSED", "price_minor": 60000}
    ).json()
    assert (changed["status"], changed["price_minor"]) == ("PAUSED", 60000)


def test_ticket_type_names_are_unique_in_an_event(
    world: World, owner: Person, organization: Organization
) -> None:
    event = world.event(organization)
    vip = world.ticket_type(event, name="VIP")
    world.ticket_type(event, name="Standard")
    body = {"name": "VIP", "price_minor": 1, "total_qty": 1}
    created = owner.post(f"/events/{event.id}/ticket-types", body)
    assert created.json()["code"] == "TICKET_TYPE_NAME_TAKEN"
    renamed = owner.patch(f"/ticket-types/{vip.id}", {"name": "Standard"})
    assert renamed.json()["code"] == "TICKET_TYPE_NAME_TAKEN"


@pytest.mark.parametrize(
    "changes",
    [
        {"total_qty": 0},
        {"total_qty": 1.5},
        {"total_qty": "5"},
        {"price_minor": -1},
        {"price_minor": 499.99},
        {"price_minor": 10**30},
        {"sold_qty": 5},
    ],
)
def test_bad_ticket_type_is_refused(
    world: World, owner: Person, organization: Organization, changes: dict[str, object]
) -> None:
    body = {"name": "Standard", "price_minor": 100, "total_qty": 5} | changes
    path = f"/events/{world.event(organization).id}/ticket-types"
    assert owner.post(path, body).status_code == 422


# ---- Gate staff ----


def test_assign_revoke_and_assign_again(
    world: World, owner: Person, organization: Organization
) -> None:
    member = world.member(organization, world.person("guard"), OrganizationRole.GATE_STAFF)
    path = f"/events/{world.event(organization).id}/staff"
    body = {"member_id": str(member.id)}
    assert owner.post(path, body).status_code == 201
    assert owner.post(path, body).json()["code"] == "ALREADY_ASSIGNED"
    assert owner.get(path).json()["items"][0]["email"] == "guard@example.com"

    assert owner.delete(f"{path}/{member.id}").status_code == 204
    assert owner.delete(f"{path}/{member.id}").status_code == 404
    assert owner.get(path).json()["items"] == []
    assert owner.post(path, body).status_code == 201


def test_only_own_gate_staff_can_be_assigned(
    world: World, owner: Person, organization: Organization
) -> None:
    manager = world.member(organization, world.person("manager"), OrganizationRole.MANAGER)
    other_team = world.organization(world.person("other"), "Other Team")
    foreign = world.member(other_team, world.person("guard"), OrganizationRole.GATE_STAFF)
    path = f"/events/{world.event(organization).id}/staff"
    assert owner.post(path, {"member_id": str(manager.id)}).json()["code"] == "NOT_GATE_STAFF"
    assert owner.post(path, {"member_id": str(foreign.id)}).status_code == 404
