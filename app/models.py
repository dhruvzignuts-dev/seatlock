"""Imports every table in one place.

SQLAlchemy only knows a table after its file is imported. The API, the worker and the
migrations all import this file, so none of them can miss a table.
"""

from app.core.database import Base
from app.modules.accounts.models import IdempotencyKey, RefreshSession, User, UserToken
from app.modules.audit.models import AuditLog
from app.modules.events.models import Event, EventStaff, TicketType
from app.modules.jobs.models import OutboxEvent, WebhookEvent
from app.modules.orders.models import Order, OrderItem
from app.modules.organizations.models import (
    Organization,
    OrganizationInvitation,
    OrganizationMember,
)
from app.modules.payments.models import Payment
from app.modules.support.models import Refund, RefundAttempt, RefundRequest
from app.modules.tickets.models import CheckIn, Ticket

__all__ = [
    "AuditLog",
    "Base",
    "CheckIn",
    "Event",
    "EventStaff",
    "IdempotencyKey",
    "Order",
    "OrderItem",
    "Organization",
    "OrganizationInvitation",
    "OrganizationMember",
    "OutboxEvent",
    "Payment",
    "RefreshSession",
    "Refund",
    "RefundAttempt",
    "RefundRequest",
    "Ticket",
    "TicketType",
    "User",
    "UserToken",
    "WebhookEvent",
]
