"""Who may call what. One table covers every protected route and every kind of user.

This is the most important security test. When you add a route, add it to ROUTES. The first
test fails if you forget.
"""

import uuid
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.main import API_PREFIX, app
from app.modules.accounts.models import PlatformRole
from app.modules.organizations.models import OrganizationRole
from tests.world import World, event_body

OWNER, MANAGER, FINANCE, GATE = "owner", "manager", "finance", "gate"
ADMIN = "admin"

# Replaced by a real member ID when the test runs.
A_MEMBER = {"member_id": "filled in by the test"}

# (method, path) -> (who may use it, a valid body). Everyone else must be refused.
ROUTES: dict[tuple[str, str], tuple[set[str], Any]] = {
    ("GET", "/organizations/{organization_id}"): ({OWNER}, None),
    ("PATCH", "/organizations/{organization_id}"): ({OWNER}, {"name": "New name"}),
    ("GET", "/organizations/{organization_id}/invitations"): ({OWNER}, None),
    ("POST", "/organizations/{organization_id}/invitations"): (
        {OWNER},
        {"email": "new@example.com", "role": "MANAGER"},
    ),
    ("GET", "/organizations/{organization_id}/members"): ({OWNER}, None),
    ("PATCH", "/organizations/{organization_id}/members/{member_id}"): (
        {OWNER},
        {"role": "GATE_STAFF"},
    ),
    ("DELETE", "/organizations/{organization_id}/members/{member_id}"): ({OWNER}, None),
    ("GET", "/organizations/{organization_id}/events"): ({OWNER, MANAGER}, None),
    ("POST", "/organizations/{organization_id}/events"): ({OWNER, MANAGER}, event_body()),
    ("GET", "/events/{event_id}"): ({OWNER, MANAGER}, None),
    ("PATCH", "/events/{event_id}"): ({OWNER, MANAGER}, {"name": "New name"}),
    ("POST", "/events/{event_id}/publish"): ({OWNER, MANAGER}, None),
    ("GET", "/events/{event_id}/ticket-types"): ({OWNER, MANAGER}, None),
    ("POST", "/events/{event_id}/ticket-types"): (
        {OWNER, MANAGER},
        {"name": "VIP", "price_minor": 1, "total_qty": 1},
    ),
    ("PATCH", "/ticket-types/{ticket_type_id}"): ({OWNER, MANAGER}, {"name": "Gold"}),
    ("GET", "/events/{event_id}/staff"): ({OWNER, MANAGER}, None),
    ("POST", "/events/{event_id}/staff"): ({OWNER, MANAGER}, A_MEMBER),
    ("DELETE", "/events/{event_id}/staff/{member_id}"): ({OWNER, MANAGER}, None),
    ("GET", "/admin/organizations"): ({ADMIN}, None),
    ("PATCH", "/admin/organizations/{organization_id}"): (
        {ADMIN},
        {"status": "SUSPENDED", "reason": "Test"},
    ),
}

# Routes without a team rule. Their own tests are in the other files.
OTHER_ROUTES = {
    ("GET", "/health"),
    ("POST", "/auth/signup"),
    ("POST", "/auth/verify-email"),
    ("POST", "/auth/login"),
    ("POST", "/auth/refresh"),
    ("POST", "/auth/logout"),
    ("POST", "/auth/forgot-password"),
    ("POST", "/auth/reset-password"),
    ("GET", "/auth/me"),
    ("POST", "/organizations"),
    ("POST", "/invitations/accept"),
    ("GET", "/events"),
}

TEAM_ROLES = {OWNER, MANAGER, FINANCE, GATE}


def test_every_route_is_covered_by_this_file() -> None:
    existing = {
        (method.upper(), path.removeprefix(API_PREFIX))
        for path, methods in app.openapi()["paths"].items()
        for method in methods
    }
    assert existing == set(ROUTES) | OTHER_ROUTES


@pytest.mark.parametrize("route", ROUTES, ids=" ".join)
def test_permissions(client: TestClient, world: World, route: tuple[str, str]) -> None:
    method, path = route
    allowed, body = ROUTES[route]

    # ---- One team with every role, and three people outside it ----
    people = {name: world.person(name) for name in (OWNER, MANAGER, FINANCE, GATE)}
    organization = world.organization(people[OWNER])
    world.member(organization, people[MANAGER], OrganizationRole.MANAGER)
    world.member(organization, people[FINANCE], OrganizationRole.FINANCE)
    gate_member = world.member(organization, people[GATE], OrganizationRole.GATE_STAFF)
    people["stranger"] = world.person("stranger")
    # The owner of a different organization is the attacker we worry about most.
    people["other owner"] = world.person("other-owner")
    world.organization(people["other owner"], "Other Team")
    people[ADMIN] = world.person(ADMIN, platform_role=PlatformRole.ADMIN)

    # The event is a draft, so nothing about it is public.
    event = world.event(organization)
    ticket_type = world.ticket_type(event)
    if body == A_MEMBER:
        body = {"member_id": str(gate_member.id)}
    else:
        people[OWNER].post(f"/events/{event.id}/staff", {"member_id": str(gate_member.id)})

    url = path.format(
        organization_id=organization.id,
        event_id=event.id,
        ticket_type_id=ticket_type.id,
        member_id=gate_member.id,
    )

    # ---- Signed out: 401, or 404 on the pages that become public after publishing ----
    becomes_public = route in {
        ("GET", "/events/{event_id}"),
        ("GET", "/events/{event_id}/ticket-types"),
    }
    signed_out = client.request(method, url, json=body)
    assert signed_out.status_code == (404 if becomes_public else 401)

    # ---- Everyone who must be refused ----
    # They go first, because a successful call may change the data.
    for name in people.keys() - allowed:
        response = people[name].send(method, url, body)
        knows_the_record = name in TEAM_ROLES or path.startswith("/admin")
        expected = 403 if knows_the_record else 404
        assert response.status_code == expected, f"{name}: {response.text}"

    # ---- Someone who is allowed ----
    # A manager where managers are allowed, because the owner is the easier case.
    name = MANAGER if MANAGER in allowed else next(iter(allowed))
    response = people[name].send(method, url, body)
    assert response.is_success, f"{name}: {response.text}"


@pytest.mark.parametrize("route", [r for r in ROUTES if "{" in r[1]], ids=" ".join)
def test_guessed_ids_are_not_found(world: World, route: tuple[str, str]) -> None:
    method, path = route
    names = ("organization_id", "event_id", "ticket_type_id", "member_id")
    url = path.format(**{name: uuid.uuid4() for name in names})
    body = ROUTES[route][1]
    if body == A_MEMBER:
        body = {"member_id": str(uuid.uuid4())}
    admin = world.person(ADMIN, platform_role=PlatformRole.ADMIN)
    assert admin.send(method, url, body).status_code == 404
