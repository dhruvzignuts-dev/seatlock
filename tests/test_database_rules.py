"""The database itself must refuse bad data, even if our Python code has a bug.

These tests write straight to the tables and skip the services on purpose.
"""

import uuid

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.orm import Session

from app.core import clock
from app.modules.audit.models import AuditLog
from app.modules.events.models import EventStaff
from app.modules.orders.models import OrderItem
from app.modules.organizations.models import OrganizationRole
from app.modules.tickets.models import CheckIn, Ticket
from tests.world import World


def assert_refused(db: Session, row: object, constraint: str) -> None:
    """Saving the row must fail because of exactly this rule."""
    db.add(row)
    with pytest.raises(IntegrityError) as error:
        db.commit()
    db.rollback()
    assert error.value.orig.diag.constraint_name == constraint


def test_models_and_migrations_describe_the_same_tables() -> None:
    command.check(Config("alembic.ini"))  # Raises an error if they differ.


@pytest.mark.parametrize(
    ("stock", "constraint"),
    [
        ({"reserved_qty": 6, "sold_qty": 5}, "ck_ticket_types_not_oversold"),
        ({"reserved_qty": -1}, "ck_ticket_types_stock_not_negative"),
        ({"sold_qty": -1}, "ck_ticket_types_stock_not_negative"),
        ({"price_minor": -1}, "ck_ticket_types_price_not_negative"),
    ],
)
def test_stock_rules(world: World, stock: dict[str, int], constraint: str) -> None:
    event = world.event(world.organization(world.person("owner")))
    with pytest.raises(IntegrityError) as error:
        world.ticket_type(event, total_qty=10, **stock)
    world.db.rollback()
    assert error.value.orig.diag.constraint_name == constraint


def test_all_stock_can_be_used_but_not_one_more(world: World) -> None:
    event = world.event(world.organization(world.person("owner")))
    ticket_type = world.ticket_type(event, total_qty=10, reserved_qty=4, sold_qty=6)
    assert ticket_type.available_qty == 0
    ticket_type.sold_qty += 1
    with pytest.raises(IntegrityError):
        world.db.commit()


def test_order_cannot_mix_tickets_of_two_events(world: World, db: Session) -> None:
    owner = world.person("owner")
    organization = world.organization(owner)
    first, second = world.event(organization), world.event(organization)
    order = world.order(owner, first)
    foreign_type = world.ticket_type(second)
    item = OrderItem(
        order_id=order.id,
        event_id=first.id,
        ticket_type_id=foreign_type.id,
        quantity=1,
        unit_price_minor=0,
    )
    assert_refused(db, item, "fk_order_items_ticket_type_id_event_id")


def test_event_cannot_use_staff_of_another_organization(world: World, db: Session) -> None:
    owner, other_owner = world.person("owner"), world.person("other")
    event = world.event(world.organization(owner))
    other_organization = world.organization(other_owner, "Other Team")
    stranger = world.member(other_organization, owner, OrganizationRole.GATE_STAFF)
    staff = EventStaff(
        event_id=event.id, member_id=stranger.id, organization_id=event.organization_id
    )
    assert_refused(db, staff, "fk_event_staff_member_id_organization_id")


def test_buyer_has_one_unfinished_order_per_event(world: World) -> None:
    owner = world.person("owner")
    event = world.event(world.organization(owner))
    world.order(owner, event, status="CONFIRMED")
    world.order(owner, event, status="PENDING")
    with pytest.raises(IntegrityError) as error:
        world.order(owner, event, status="CLOSING")
    world.db.rollback()
    assert error.value.orig.diag.constraint_name == "uq_orders_one_live_hold"


def test_ticket_can_be_admitted_only_once(world: World, db: Session) -> None:
    owner, guard = world.person("owner"), world.person("guard")
    organization = world.organization(owner)
    member = world.member(organization, guard, OrganizationRole.GATE_STAFF)
    event = world.event(organization)
    ticket_type = world.ticket_type(event)
    order = world.order(owner, event)
    item = OrderItem(
        order_id=order.id,
        event_id=event.id,
        ticket_type_id=ticket_type.id,
        quantity=1,
        unit_price_minor=0,
    )
    staff = EventStaff(event_id=event.id, member_id=member.id, organization_id=organization.id)
    db.add_all([item, staff])
    db.commit()
    ticket = Ticket(order_item_id=item.id, event_id=event.id, unit_no=1)
    db.add(ticket)
    db.commit()

    def scan(result: str) -> CheckIn:
        return CheckIn(
            staff_id=staff.id,
            event_id=event.id,
            ticket_id=ticket.id,
            client_scan_id=uuid.uuid4(),
            request_hash="hash",
            gate_name="Gate 1",
            result=result,
        )

    db.add_all([scan("ADMITTED"), scan("ALREADY_USED")])
    db.commit()
    assert_refused(db, scan("ADMITTED"), "uq_check_ins_one_admission")


@pytest.mark.parametrize(
    "statement", ["UPDATE audit_logs SET action = 'X'", "DELETE FROM audit_logs"]
)
def test_audit_history_cannot_be_changed(db: Session, statement: str) -> None:
    db.add(AuditLog(action="TEST", entity_type="test", request_id="test", created_at=clock.now()))
    db.commit()
    with pytest.raises(DBAPIError, match="cannot be changed or deleted"):
        db.execute(text(statement))
