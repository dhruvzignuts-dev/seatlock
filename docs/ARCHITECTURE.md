# How the code works

## The running parts

```mermaid
flowchart LR
    Client[Browser or app] --> API
    API --> PG[(PostgreSQL)]
    API -. "wake up" .-> Redis[(Redis)]
    Scheduler -. "every minute" .-> Redis
    Redis -.-> Worker
    Worker --> PG
    Worker --> Mail[Mail server]
```

| Part | Job |
| --- | --- |
| API | Answers requests |
| PostgreSQL | Stores everything important. It is the only source of truth |
| Worker | Does slow work, such as sending email |
| Scheduler | A clock that starts regular jobs |
| Redis | Carries messages to the worker. It can be lost without losing data |

This is a **modular monolith**: one program, divided into clear modules. It is much simpler to run and test than many small services.

## The layers

```mermaid
flowchart TD
    R["routes.py<br/>receives the request"] --> S["service.py<br/>makes the decisions"]
    W["worker.py<br/>runs in the background"] --> S
    S --> Q["repository.py<br/>runs the queries"]
    Q --> D[(PostgreSQL)]
```

## One request, step by step

An owner publishes an event: `POST /api/v1/events/{event_id}/publish`.

1. **`core/logging.py`**: `RequestIdMiddleware` gives the request an ID. The same ID appears in the response, the logs and the audit history.
2. **`accounts/dependencies.py`**: the route asks for `current: VerifiedUser`. FastAPI reads the `Authorization` header, checks the JWT, checks that the login has not ended, and checks that the email is verified. If something is wrong, the route never starts.
3. **`events/routes.py`**: `publish_event` passes the user and the event ID to the service.
4. **`events/service.py`**: `publish_event` does the real work:
   - `_lock_event_for_team` finds the event, locks its organization and then the event, and calls `require_role`;
   - it checks that the event is a draft and the organization is approved;
   - it collects every other problem, so the organizer can fix them all at once;
   - it changes the status and adds an audit entry;
   - `db.commit()` saves both together.
5. **`events/schemas.py`**: `TeamEventResponse` decides which fields the owner sees.

If any check fails, the service raises an error such as `ConflictError`. Nothing was committed, so nothing changed. `core/errors.py` turns the error into the shared JSON format.

## Login

A login gives two tokens:

| | Access token | Refresh token |
| --- | --- | --- |
| Lasts | 15 minutes | 7 days from the login |
| Form | JWT, signed by us | Random text |
| Stored in the database | No | Only its hash |
| Used for | Every request | Getting new tokens |

**Logout works immediately.** The JWT contains a session ID. On every request, `authenticate` checks that this session is still active. A JWT alone could not be stopped before it expires.

**A stolen refresh token is noticed.** Each refresh token works once. If an old one is used again, two people have it, so the whole login ends. See `refresh_login`.

**Roles are not in the JWT.** They are read from the database each time, so a removed team member loses access at once.

## Permissions

There are two kinds of role:

- **Platform role** on the user: `USER`, `SUPPORT` or `ADMIN`.
- **Team role** on the membership: `OWNER`, `MANAGER`, `FINANCE` or `GATE_STAFF`. One person can have different roles in different organizations.

`require_role` in `organizations/permissions.py` checks every team action. Not a member gives 404, a member with the wrong role gives 403. `tests/test_permissions.py` checks every route with every kind of user.

A platform admin is not automatically a member of every team. Admins approve and suspend organizers through their own routes.

## Reliable background work: the outbox

Imagine the API saves an account and then sends an email. If the server crashes between the two, the email is lost forever.

So we save the task in the same transaction as the account, in `outbox_events`:

```mermaid
sequenceDiagram
    participant API
    participant DB as PostgreSQL
    participant Worker
    participant Mail
    API->>DB: save account + email task (one commit)
    API-->>Worker: wake up (through Redis)
    Worker->>DB: take the task for 2 minutes
    Worker->>Mail: send
    Worker->>DB: mark as done
```

- **Redis is down:** the scheduler looks for waiting tasks every minute.
- **The mail server is down:** the task is retried after 30 seconds, 2 minutes, 10 minutes, and then every hour.
- **The worker crashes:** after 2 minutes, another worker may take the task.
- **A task runs twice:** this is possible, so every handler must be safe to repeat. The person gets a second email with another working token.

The task never contains the emailed token. The worker creates it when it sends the email, so no readable token is stored in the database.

## Two people at the same moment

Checking first and changing later is not safe. Two owners could remove each other: both checks see two owners, and the team ends with none.

We use two tools:

- **Locks.** `SELECT ... FOR UPDATE` makes the second request wait. It then sees the new state. Actions that change a team lock the organization, and actions that change sessions lock the user.
- **Constraints.** The database refuses impossible data. For example, `reserved_qty + sold_qty <= total_qty` makes overselling impossible, even with a bug in our code.

Everyone takes locks in the same order (see the coding rules). Otherwise, two requests could each hold what the other needs.

## Event rules

| Rule | Where |
| --- | --- |
| Sales include the opening moment and exclude the closing moment | `Event.is_on_sale` |
| The sales start and the queue setting are frozen once sales start | `_check_event_changes` |
| The buyer limit can only go up after sales start | `_check_event_changes` |
| Venue and schedule are frozen after the first order | `_check_event_changes` |
| Capacity cannot go below tickets held and sold | `update_ticket_type` and a constraint |
| A suspended organizer's events disappear from public pages | `get_event`, `public_events_query` |

## Where to start reading

1. `app/main.py`: the start of the API.
2. `app/modules/accounts/routes.py`, then `service.py`: a complete module.
3. `app/modules/organizations/permissions.py`: the security rules.
4. `app/modules/events/service.py`: the most business rules.
5. `tests/test_events.py`: the same rules, written as examples.
