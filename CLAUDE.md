# SeatLock: instructions for Claude Code

Event ticketing backend. FastAPI + PostgreSQL 17 + Redis/Celery, Python 3.13, `uv`. The developer is learning, so prefer simple, readable code and explain the reason for non-obvious choices.

## Read first

- @docs/CODING_RULES.md: the rules for all code here. Always follow them.
- `docs/ARCHITECTURE.md`: how a request flows, locks, outbox, permissions.
- `docs/DATABASE.md`: every table, field, constraint and allowed status.

## Commands

```bash
make up        # build and start everything (needs Docker)
make check     # lint + tests; must pass before work is finished
make test      # tests only; needs PostgreSQL from `make up`
uv run pytest tests/test_events.py -k publish    # one group of tests
make format    # fix style
make migration name="add something"              # after changing a model
```

## Status

Steps 1–3 of 9 are done: setup and tables, accounts, organizers and events. **Build only the step you are asked for.**

| Step | What it adds |
| --- | --- |
| 4 | Orders: 10-minute hold, stock, buyer limit, idempotency, expiry, free tickets |
| 5 | Stripe test-mode payments, webhook inbox, reconciliation, late payments |
| 6 | Signed QR tickets, gate preview and check-in |
| 7 | Event cancellation, refunds, support |
| 8 | Redis waiting queue and rate limits |
| 9 | Reports, load tests, backup practice, final documents |

`orders`, `payments`, `tickets` and `support` contain only `models.py` for now.

## Decisions that are already approved: do not change them

- Login uses JWT access tokens plus stored, rotating refresh tokens.
- There is **no buyer quota table**. The limit is counted from the buyer's PENDING, CLOSING and CONFIRMED orders for the event, after locking the buyer's `users` row.
- General admission only: stock is a number per ticket type, not seat numbers.
- One currency, INR, stored as whole paise.
- Refunds are for a whole order, never for part of one.

`events.queue_enabled` and the payment status `NEEDS_REVIEW` were added after the approved plan. Confirm them with the reviewer before building on them.

## Rules that are easy to break

1. Never call Stripe, email or any other service while a database transaction is open.
2. Take locks in this order: organization, event, order, buyer's user row, ticket types by ID, payment, tickets by ID, refund.
3. Take the organization from the record (`event.organization_id`), never from what the caller claims.
4. Not a member: 404. Member with the wrong role: 403.
5. Use `clock.now()`, never `datetime.now()`.
6. Never log or store passwords, tokens, QR codes or card data. Never put them in audit details or outbox payloads.
7. Write the audit entry in the same transaction as the change.
8. Never edit a migration that has been committed. Create a new one.
9. Every new route goes into `tests/test_permissions.py`.
10. Never commit `.env`.
