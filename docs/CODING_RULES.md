# Coding rules

These rules keep the code easy to read and safe to change. Each one has a reason. If a rule makes some code worse, discuss it and update this file.

## 1. Put code in the right layer

| File in a module | Its job | It must not |
| --- | --- | --- |
| `routes.py` | Receive the request, call one service function, build the response | Contain business rules or queries |
| `schemas.py` | Describe and check request and response bodies | Use the database |
| `service.py` | Make the decisions, control the transaction, write the audit entry | Know about HTTP requests or status codes |
| `repository.py` | Run database queries | Make decisions or commit |
| `models.py` | Describe tables and their constraints | Contain workflows |

**Why:** the API and the background worker call the same service, so a rule is written once.

Do not create empty layers. A module that only needs `models.py` has only `models.py`.

## 2. Write for the next reader

- Use full words: `organization_id`, not `org` or `oid`.
- Name functions after what they do: `invite_member`, `publish_event`.
- Name true/false values as a question: `is_on_sale`, `has_any_order`.
- Prefer several simple lines to one clever line.
- Keep one function to one job. If you need a comment such as "part two", make a second function.
- Add type hints to every parameter and return value.
- Give rules a name: `LEASE = timedelta(minutes=2)`, not a bare `120` in the code.

## 3. Comments explain why

The code already says *what* it does. A comment gives the reason, or the danger.

```python
# Bad: repeats the code
# Set status to replaced
older.status = InvitationStatus.REPLACED

# Good: explains something the code cannot say
db.flush()  # Close the old one first: only one invitation may be open at a time.
```

Every file starts with a short description. Update the comment when you change the code; a wrong comment is worse than none.

## 4. Protect the data twice

- The service checks a rule to give a helpful message.
- The database enforces the same rule with a constraint, because two requests can pass the check at the same moment.
- Give every constraint a clear name and translate it with `flush_or_raise`.

## 5. Keep transactions short

- One service function is one action. It commits once, at the end.
- If it raises an error before the commit, nothing is saved.
- Never call another service (Stripe, email) inside a transaction. Save an outbox task, commit, and let the worker do it.
- Lock rows before reading values that decide something.
- Always lock in this order, or two requests can wait for each other forever: organization, event, order, buyer's user row, ticket types by ID, payment, tickets by ID, refund. Skip the ones you do not need.

## 6. Check permissions in one place

- Team actions call `require_role` in `organizations/permissions.py`.
- Take the organization from the record itself, never from the caller.
- Not a member: 404, so nobody can discover records by guessing IDs. Member with the wrong role: 403.
- Read roles from the database on every request. Do not put them in the JWT.

## 7. Keep secrets secret

- Secrets live in `.env`, which Git ignores. `.env.example` contains only placeholders.
- Store passwords as Argon2id hashes and random tokens as SHA-256 hashes.
- Never log or store a readable password, token, QR code or card number.
- Give the same answer for "wrong password" and "unknown email".

## 8. Money and time

- Money is a whole number of paise: Rs 500 is `50000`. Never use `float`.
- Times always have a time zone and are stored in UTC. An event also stores its venue's time zone name for display.
- Get the time from `clock.now()`, so tests can control it.
- Time windows include the start and exclude the end.

## 9. API style

- Addresses use plural nouns: `/events/{event_id}/ticket-types`.
- `GET` reads, `POST` creates or performs an action, `PATCH` changes some fields, `DELETE` removes.
- Lists always use `Paging` and return `items` and `next_cursor`.
- Raise an `AppError` subclass with a stable code such as `LAST_OWNER`. Programs read the code; people read the message.
- Public and team responses are separate classes, so an internal field cannot appear in public by accident.

## 10. Changing tables

1. Change the model.
2. Run `make migration name="what changed"`.
3. Read the generated file. It is a draft, not a finished migration.
4. Run `make migrate`, then `make check`.
5. Update `docs/DATABASE.md`.

Never edit a migration that is already committed. Other people may have run it.

## 11. Tests

- Every rule gets a test, and so does every bug you fix.
- Name a test as a sentence: `test_last_owner_cannot_leave_or_change_role`.
- Test what must be refused, not only what works.
- Rules about simultaneous requests need a test with real threads.
- Use the helpers in `tests/world.py`, so each test shows only what matters.
- Add every new route to `tests/test_permissions.py`.

## 12. Git

- Work on a branch, such as `step-4-orders`.
- Make small commits that say what changed: `Add seven-day invitation expiry`.
- Run `make check` before every commit.
- Check `git status` before committing, and never commit `.env`.
