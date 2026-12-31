# Database guide

SeatLock has 21 tables. The code is in `models.py` inside each module, and the first migration creates everything.

## Conventions

- Every `id` is a random UUID, so nobody can guess the next one.
- `timestamptz` stores an exact moment in UTC.
- Fields ending in `_minor` are money in paise (Rs 500 is `50000`).
- Fields ending in `_hash` hold a hash, never the original secret.
- A status is text with a constraint that lists the allowed values.
- "Links to" is a foreign key: the database refuses a value that does not exist in the other table.

## Allowed statuses

| Field | Values |
| --- | --- |
| `events.status` | `DRAFT`, `PUBLISHED`, `COMPLETED`, `CANCELLED` |
| `orders.status` | `PENDING`, `CLOSING`, `CONFIRMED`, `EXPIRED`, `CANCELLED` |
| `organization_invitations.role` | `OWNER`, `MANAGER`, `FINANCE`, `GATE_STAFF` |
| `organization_invitations.status` | `OPEN`, `ACCEPTED`, `REPLACED` |
| `organization_members.role` | `OWNER`, `MANAGER`, `FINANCE`, `GATE_STAFF` |
| `organization_members.status` | `ACTIVE`, `INACTIVE` |
| `organizations.status` | `PENDING`, `ACTIVE`, `SUSPENDED` |
| `payments.status` | `CREATING`, `OPEN`, `SUCCEEDED`, `EXPIRED`, `NEEDS_REVIEW` |
| `refund_attempts.status` | `PENDING`, `SUCCEEDED`, `FAILED` |
| `refund_requests.status` | `OPEN`, `APPROVED`, `REJECTED` |
| `refunds.status` | `PENDING`, `SUCCEEDED`, `FAILED` |
| `ticket_types.status` | `ON_SALE`, `PAUSED` |
| `tickets.status` | `VALID`, `USED`, `VOID` |
| `user_tokens.purpose` | `VERIFY_EMAIL`, `RESET_PASSWORD` |
| `users.platform_role` | `USER`, `SUPPORT`, `ADMIN` |
| `users.status` | `ACTIVE`, `DISABLED` |
| `webhook_events.status` | `PENDING`, `PROCESSED`, `FAILED` |

## Tables at a glance

| Table | What it stores | Used from |
| --- | --- | --- |
| [`users`](#users) | One row per person. Everyone signs in here, whether buyer, organizer, support or admin. | Step 2 |
| [`user_tokens`](#user_tokens) | One-time links sent by email, for verifying an address or resetting a password. | Step 2 |
| [`refresh_sessions`](#refresh_sessions) | Keeps users signed in, and lets us end a login. The JWT access token itself is not stored. | Step 2 |
| [`idempotency_keys`](#idempotency_keys) | Remembers requests already handled, so a retry returns the first result instead of repeating it. | Step 4 |
| [`organizations`](#organizations) | The organizer teams that run events. | Step 3 |
| [`organization_members`](#organization_members) | Who belongs to which organization, and in what role. | Step 3 |
| [`organization_invitations`](#organization_invitations) | Invitations sent by email to join a team. | Step 3 |
| [`events`](#events) | Each event, with its venue, dates, sales window and buying rules. | Step 3 |
| [`event_staff`](#event_staff) | Which team members work the gate at which event. | Step 3 |
| [`ticket_types`](#ticket_types) | Price and stock for each kind of ticket, such as Standard or VIP. | Step 3 |
| [`orders`](#orders) | One purchase by one buyer for one event. Also used to count the buyer limit. | Step 4 |
| [`order_items`](#order_items) | The lines in an order, such as 2 Standard tickets. | Step 4 |
| [`tickets`](#tickets) | One row per entry right. Two tickets in one order make two rows. | Step 4 |
| [`check_ins`](#check_ins) | Every scan at the gate, whether the person was admitted or refused. | Step 6 |
| [`payments`](#payments) | The Stripe payment for an order. Free orders have none. | Step 5 |
| [`refunds`](#refunds) | The full amount owed back for a payment. | Step 7 |
| [`refund_attempts`](#refund_attempts) | Each try at sending a refund through Stripe. | Step 7 |
| [`refund_requests`](#refund_requests) | Refund requests filed by support, waiting for a finance decision. | Step 7 |
| [`audit_logs`](#audit_logs) | History of sensitive actions: who did what, when and why. | Step 2 |
| [`webhook_events`](#webhook_events) | Inbox: messages received from Stripe, saved before they are processed. | Step 5 |
| [`outbox_events`](#outbox_events) | Outbox: our own background tasks, such as sending a receipt or a refund. | Step 2 |

## Every table

### users

One row per person. Everyone signs in here, whether buyer, organizer, support or admin.

| Field | Type | Can be empty | Links to | Purpose |
| --- | --- | --- | --- | --- |
| `id` | uuid | No |  | Unique ID of this account. |
| `email_norm` | text | No |  | Login email in one standard form (trimmed, same case), so the same address cannot register twice. |
| `password_hash` | text | No |  | Argon2id hash used to check the password at login. The real password is never stored. |
| `platform_role` | text | No |  | Platform-wide role: normal user, support or platform admin. Team roles are in organization_members. |
| `status` | text | No |  | Whether the account is active and allowed to sign in. |
| `verified_at` | timestamptz | Yes |  | When the email was confirmed. Empty means not verified, so the person cannot buy yet. |
| `created_at` | timestamptz | No |  | When the account was created. |

Rules:

- **Unique:** `email_norm`. One account per email address.
- **Service rule:** `Lock the buyer's row before counting`. Two tabs cannot both pass the buyer limit check.

### user_tokens

One-time links sent by email, for verifying an address or resetting a password.

| Field | Type | Can be empty | Links to | Purpose |
| --- | --- | --- | --- | --- |
| `id` | uuid | No |  | Unique ID of this token record. |
| `user_id` | uuid | No | `users.id` | The account this link belongs to. |
| `purpose` | text | No |  | What the link is for, so a password reset link cannot be used to verify an email. |
| `token_hash` | text | No |  | Hash of the secret in the link, so a database leak does not expose working links. |
| `expires_at` | timestamptz | No |  | When the link stops working. |
| `used_at` | timestamptz | Yes |  | When the link was used. Once filled, it cannot be used again. |

Rules:

- **Unique:** `token_hash`. Each link is unique.

### refresh_sessions

Keeps users signed in, and lets us end a login. The JWT access token itself is not stored.

| Field | Type | Can be empty | Links to | Purpose |
| --- | --- | --- | --- | --- |
| `id` | uuid | No |  | Unique ID of this refresh token record. |
| `user_id` | uuid | No | `users.id` | The signed-in account. |
| `token_hash` | text | No |  | Hash of the refresh token, used to find it when the user asks for a new JWT. |
| `family_id` | uuid | No |  | Groups all refresh tokens from one login. The JWT carries it as its session ID. |
| `expires_at` | timestamptz | No |  | When this refresh token stops working (seven-day session). |
| `revoked_at` | timestamptz | Yes |  | When it was replaced or logged out. Reusing a revoked token ends the whole family. |

Rules:

- **Unique:** `token_hash`. Each refresh token is unique.

### idempotency_keys

Remembers requests already handled, so a retry returns the first result instead of repeating it.

| Field | Type | Can be empty | Links to | Purpose |
| --- | --- | --- | --- | --- |
| `id` | uuid | No |  | Unique ID of this retry record. |
| `user_id` | uuid | No | `users.id` | Who sent the request. Keys are separate for each user. |
| `operation` | text | No |  | Which action the key covers, including its target, such as checkout for one order. |
| `key` | text | No |  | The Idempotency-Key value sent by the client. |
| `request_hash` | text | No |  | Fingerprint of the request. Same key with different input returns 409. |
| `result_id` | uuid | Yes |  | ID of the record that was created, such as the order. Empty until the work finishes. |
| `http_status` | integer | Yes |  | Response code to return again on a retry. Empty until the work finishes. |
| `expires_at` | timestamptz | No |  | When the key can be cleaned up (kept at least 24 hours). |

Rules:

- **Unique:** `user_id, operation, key`. The same request is handled only once.

### organizations

The organizer teams that run events.

| Field | Type | Can be empty | Links to | Purpose |
| --- | --- | --- | --- | --- |
| `id` | uuid | No |  | Unique ID of this organization. |
| `created_by` | uuid | No | `users.id` | The person who applied and became the first owner. |
| `name` | text | No |  | Organizer name shown to people. |
| `status` | text | No |  | PENDING, ACTIVE or SUSPENDED. Only an ACTIVE organizer can publish and sell. |
| `created_at` | timestamptz | No |  | When the organization applied. |

### organization_members

Who belongs to which organization, and in what role.

| Field | Type | Can be empty | Links to | Purpose |
| --- | --- | --- | --- | --- |
| `id` | uuid | No |  | Unique ID of this membership. |
| `organization_id` | uuid | No | `organizations.id` | The team the person belongs to. |
| `user_id` | uuid | No | `users.id` | The person who is a member. |
| `role` | text | No |  | Role in this team only: owner, manager, finance or gate staff. |
| `status` | text | No |  | Whether the membership is active. Former members are deactivated, not deleted. |

Rules:

- **Unique:** `organization_id, user_id`. A person has one membership per team.
- **Unique:** `id, organization_id`. Needed by the event_staff link.

### organization_invitations

Invitations sent by email to join a team.

| Field | Type | Can be empty | Links to | Purpose |
| --- | --- | --- | --- | --- |
| `id` | uuid | No |  | Unique ID of this invitation. |
| `organization_id` | uuid | No | `organizations.id` | The team the person is invited to. |
| `invited_by` | uuid | No | `users.id` | The owner who sent the invitation. |
| `email_norm` | text | No |  | Invited email. It must match the verified email of the person who accepts. |
| `role` | text | No |  | Team role the person gets on accepting. It can never be a platform role. |
| `token_hash` | text | No |  | Hash of the secret in the invitation link. |
| `status` | text | No |  | Whether the invitation is still open or already used. |
| `expires_at` | timestamptz | No |  | When the invitation stops working. |

Rules:

- **Unique:** `token_hash`. Each invitation link is unique.
- **Unique (conditional):** `organization_id, email_norm while open`. Only one open invitation per person and team.

### events

Each event, with its venue, dates, sales window and buying rules.

| Field | Type | Can be empty | Links to | Purpose |
| --- | --- | --- | --- | --- |
| `id` | uuid | No |  | Unique ID of this event. |
| `organization_id` | uuid | No | `organizations.id` | The organizer that owns the event. All team access checks start here. |
| `name` | text | No |  | Event title shown to buyers. |
| `venue` | text | No |  | Where the event takes place. |
| `timezone` | text | No |  | Time zone of the venue, used to show local times. |
| `starts_at` | timestamptz | No |  | When the event starts. Entry opens one hour before. |
| `ends_at` | timestamptz | No |  | When the event ends. Entry stops at this time. |
| `sales_start` | timestamptz | No |  | When buying opens. This exact moment is included. |
| `sales_end` | timestamptz | No |  | When buying closes. This exact moment is excluded. |
| `max_per_buyer` | integer | No |  | Most tickets one buyer can hold or own for this event. |
| `queue_enabled` | boolean | No |  | Turns on the waiting queue for a busy sale. Set it before sales open. |
| `status` | text | No |  | DRAFT, PUBLISHED, COMPLETED or CANCELLED. Controls visibility, sales and entry. |
| `cancelled_at` | timestamptz | Yes |  | When the event was cancelled. Empty if it was not. |

Rules:

- **Unique:** `id, organization_id`. Needed by the event_staff link.
- **Check:** `sales_start < sales_end <= starts_at < ends_at`. Dates are always in a sensible order.
- **Check:** `max_per_buyer > 0`. The buyer limit is always a positive number.

### event_staff

Which team members work the gate at which event.

| Field | Type | Can be empty | Links to | Purpose |
| --- | --- | --- | --- | --- |
| `id` | uuid | No |  | Unique ID of this gate assignment. |
| `event_id` | uuid | No | `events.id` | The event the person works at. |
| `member_id` | uuid | No | `organization_members.id` | The team member who is assigned. |
| `organization_id` | uuid | No | `events.organization_id and organization_members.organization_id` | Shared by both links, so staff from another organizer cannot be assigned. |
| `assigned_at` | timestamptz | No |  | When the assignment was made. |
| `revoked_at` | timestamptz | Yes |  | When access was removed. Checked on every scan. |

Rules:

- **Unique:** `event_id, member_id`. A person is assigned to an event once.
- **Unique:** `id, event_id`. Needed by the check_ins link.

### ticket_types

Price and stock for each kind of ticket, such as Standard or VIP.

| Field | Type | Can be empty | Links to | Purpose |
| --- | --- | --- | --- | --- |
| `id` | uuid | No |  | Unique ID of this ticket type. |
| `event_id` | uuid | No | `events.id` | The event these tickets are for. |
| `name` | text | No |  | Name such as Standard or VIP. |
| `status` | text | No |  | Whether this type is on sale or paused. |
| `price_minor` | bigint | No |  | Current price in paise (₹500 = 50000). Zero means free. |
| `total_qty` | integer | No |  | Total tickets of this type that can be sold. |
| `reserved_qty` | integer | No |  | Tickets held right now by unpaid orders. |
| `sold_qty` | integer | No |  | Tickets already sold. Refunded tickets stay counted and are not resold. |

Rules:

- **Unique:** `id, event_id`. Needed by the order_items link.
- **Unique:** `event_id, name`. Two types in one event cannot share a name.
- **Check:** `reserved_qty + sold_qty <= total_qty`. Tickets can never be oversold.
- **Check:** `reserved_qty >= 0 and sold_qty >= 0`. Stock counts never go negative.
- **Check:** `price_minor >= 0`. A price is zero (free) or more.

### orders

One purchase by one buyer for one event. Also used to count the buyer limit.

| Field | Type | Can be empty | Links to | Purpose |
| --- | --- | --- | --- | --- |
| `id` | uuid | No |  | Unique ID of this order. |
| `buyer_id` | uuid | No | `users.id` | Who is buying. Used with event_id to count tickets toward max_per_buyer. |
| `event_id` | uuid | No | `events.id` | The event being booked. |
| `status` | text | No |  | PENDING, CLOSING, CONFIRMED, EXPIRED or CANCELLED. The first three count toward the buyer limit. |
| `currency` | text | No |  | Currency of the total. Only INR in this release. |
| `total_minor` | bigint | No |  | Order total in paise, calculated by the server and never by the browser. |
| `hold_expires_at` | timestamptz | No |  | Payment deadline: ten minutes or event start, whichever is first. |
| `created_at` | timestamptz | No |  | When the tickets were reserved. |
| `confirmed_at` | timestamptz | Yes |  | When payment was verified, or when a free order was confirmed. |
| `close_reason` | text | Yes |  | Why the order is closing or closed, such as timed out, buyer withdrew or event cancelled. |

Rules:

- **Unique:** `id, event_id`. Needed by the order_items link.
- **Unique (conditional):** `buyer_id, event_id while PENDING or CLOSING`. A buyer has one live hold per event.
- **Index:** `buyer_id, event_id`. Finds a buyer's orders quickly when checking the limit.
- **Service rule:** `Units on PENDING, CLOSING and CONFIRMED orders + new units <= max_per_buyer`. Enforces the buyer limit. Replaces the old buyer_event_quotas table.
- **Service rule:** `At least one order_items row`. An order is never empty.

### order_items

The lines in an order, such as 2 Standard tickets.

| Field | Type | Can be empty | Links to | Purpose |
| --- | --- | --- | --- | --- |
| `id` | uuid | No |  | Unique ID of this order line. |
| `order_id` | uuid | No | `orders.id` | The order this line belongs to. |
| `event_id` | uuid | No | `orders.event_id and ticket_types.event_id` | Shared by both links, so one order cannot mix tickets from different events. |
| `ticket_type_id` | uuid | No | `ticket_types.id` | The kind of ticket chosen. |
| `quantity` | integer | No |  | How many of this type. Added up to check the buyer limit. |
| `unit_price_minor` | bigint | No |  | Price per ticket in paise at booking time, so later price changes do not affect it. |

Rules:

- **Unique:** `order_id, ticket_type_id`. A ticket type appears once per order.
- **Unique:** `id, event_id`. Needed by the tickets link.
- **Check:** `quantity > 0`. Every line has at least one ticket.

### tickets

One row per entry right. Two tickets in one order make two rows.

| Field | Type | Can be empty | Links to | Purpose |
| --- | --- | --- | --- | --- |
| `id` | uuid | No |  | Unique ID of this ticket. |
| `order_item_id` | uuid | No | `order_items.id` | The order line this ticket came from. |
| `event_id` | uuid | No | `order_items.event_id` | The event it gives entry to. Always the same as its order line. |
| `unit_no` | integer | No |  | Position within the line (1, 2, 3), so a retry cannot issue the same ticket twice. |
| `qr_version` | integer | No |  | Version inside the QR code. A code with an old version is refused. |
| `status` | text | No |  | VALID, USED or VOID. Only a VALID ticket can be admitted. |
| `issued_at` | timestamptz | No |  | When the ticket was created. |
| `used_at` | timestamptz | Yes |  | When the person entered. Kept even if the event is cancelled later. |

Rules:

- **Unique:** `order_item_id, unit_no`. A retry cannot issue a duplicate ticket.
- **Unique:** `id, event_id`. Needed by the check_ins link.

### check_ins

Every scan at the gate, whether the person was admitted or refused.

| Field | Type | Can be empty | Links to | Purpose |
| --- | --- | --- | --- | --- |
| `id` | uuid | No |  | Unique ID of this scan. |
| `staff_id` | uuid | No | `event_staff.id` | The gate assignment that made the scan. |
| `event_id` | uuid | No | `event_staff.event_id and tickets.event_id` | The event selected on the scanner. |
| `ticket_id` | uuid | Yes | `tickets.id` | The ticket scanned. Empty when the code is invalid or for another event. |
| `client_scan_id` | uuid | No |  | ID made by the device for each scan, so a network retry returns the same decision. |
| `request_hash` | text | No |  | Fingerprint of the scan. Same scan ID with different contents returns 409. |
| `gate_name` | text | No |  | Which gate made the scan, used in the attendance report. |
| `result` | text | No |  | Decision given, such as ADMITTED, ALREADY_USED, INVALID, WRONG_EVENT or VOID. |
| `scanned_at` | timestamptz | No |  | When the decision was made. |

Rules:

- **Unique:** `staff_id, client_scan_id`. A repeated scan request is saved once.
- **Unique (conditional):** `ticket_id where result = ADMITTED`. A ticket can be admitted only once, even with two gates.

### payments

The Stripe payment for an order. Free orders have none.

| Field | Type | Can be empty | Links to | Purpose |
| --- | --- | --- | --- | --- |
| `id` | uuid | No |  | Unique ID of this payment. |
| `order_id` | uuid | No | `orders.id` | The order being paid for. Only one payment per order. |
| `session_id` | text | Yes |  | Stripe Checkout session ID. Empty until Stripe replies. |
| `intent_id` | text | Yes |  | Stripe payment reference, used to match the charge. |
| `amount_minor` | bigint | No |  | Amount to collect in paise. Checked against what Stripe reports. |
| `currency` | text | No |  | Currency of the payment. Only INR in this release. |
| `status` | text | No |  | CREATING, OPEN, SUCCEEDED, EXPIRED or NEEDS_REVIEW (amount or identity does not match). |
| `created_at` | timestamptz | No |  | When the payment was started. |
| `dispute_status` | text | Yes |  | State of a bank dispute, if any. An open dispute blocks entry and refunds. |

Rules:

- **Unique:** `order_id`. One payment per order.
- **Unique:** `session_id`. A Stripe session belongs to one payment.
- **Unique:** `intent_id`. A Stripe charge belongs to one payment.

### refunds

The full amount owed back for a payment.

| Field | Type | Can be empty | Links to | Purpose |
| --- | --- | --- | --- | --- |
| `id` | uuid | No |  | Unique ID of this refund. |
| `payment_id` | uuid | No | `payments.id` | The payment being returned. Only one refund per payment. |
| `approved_by` | uuid | Yes | `users.id` | Who approved it. Empty for automatic refunds, such as a cancelled event. |
| `amount_minor` | bigint | No |  | Amount to return in paise. Always the full payment. |
| `reason` | text | No |  | Why the money is being returned. |
| `status` | text | No |  | PENDING, SUCCEEDED or FAILED. |
| `created_at` | timestamptz | No |  | When the refund was recorded. |

Rules:

- **Unique:** `payment_id`. One refund per payment.

### refund_attempts

Each try at sending a refund through Stripe.

| Field | Type | Can be empty | Links to | Purpose |
| --- | --- | --- | --- | --- |
| `id` | uuid | No |  | Unique ID of this attempt. |
| `refund_id` | uuid | No | `refunds.id` | The refund being sent. |
| `provider_key` | text | No |  | Key sent to Stripe, so repeating the same attempt cannot refund twice. |
| `stripe_refund_id` | text | Yes |  | Stripe's refund ID. Empty until Stripe replies. |
| `status` | text | No |  | Whether this attempt is unresolved, succeeded or failed. |
| `last_error` | text | Yes |  | Last error, with private details removed. |
| `created_at` | timestamptz | No |  | When the attempt was made. |

Rules:

- **Unique:** `provider_key`. Each attempt has its own Stripe key.
- **Unique:** `stripe_refund_id`. A Stripe refund is recorded once.
- **Unique (conditional):** `refund_id while unresolved or succeeded`. No second attempt until the last one has clearly failed.

### refund_requests

Refund requests filed by support, waiting for a finance decision.

| Field | Type | Can be empty | Links to | Purpose |
| --- | --- | --- | --- | --- |
| `id` | uuid | No |  | Unique ID of this request. |
| `order_id` | uuid | No | `orders.id` | The order the buyer wants refunded. |
| `requested_by` | uuid | No | `users.id` | The support agent who filed it. |
| `reason` | text | No |  | Why the buyer is asking. |
| `status` | text | No |  | OPEN, APPROVED or REJECTED. |
| `created_at` | timestamptz | No |  | When it was filed. |
| `decided_at` | timestamptz | Yes |  | When it was approved or rejected. Who decided is in audit_logs. |

Rules:

- **Unique (conditional):** `order_id while OPEN`. Only one open request per order.

### audit_logs

History of sensitive actions: who did what, when and why.

| Field | Type | Can be empty | Links to | Purpose |
| --- | --- | --- | --- | --- |
| `id` | uuid | No |  | Unique ID of this audit entry. |
| `actor_id` | uuid | Yes | `users.id` | Who did it. Empty when the system did it. |
| `organization_id` | uuid | Yes | `organizations.id` | Which organizer it concerns. Empty for platform actions. |
| `action` | text | No |  | What was done, such as approving a refund. |
| `entity_type` | text | No |  | Kind of record affected, such as order or event. |
| `entity_id` | uuid | Yes |  | ID of the affected record. Not a foreign key, because the table varies. |
| `request_id` | text | No |  | Links the entry to the technical logs of the same request. |
| `details` | jsonb | No |  | Extra context such as the reason. Never passwords, card data or QR codes. |
| `created_at` | timestamptz | No |  | When it happened. |

### webhook_events

Inbox: messages received from Stripe, saved before they are processed.

| Field | Type | Can be empty | Links to | Purpose |
| --- | --- | --- | --- | --- |
| `id` | uuid | No |  | Unique ID of this inbox row. |
| `stripe_event_id` | text | No |  | Stripe's ID for the message, so a repeated delivery is ignored. |
| `event_type` | text | No |  | What the message is about, such as a completed checkout. |
| `object_id` | text | No |  | Stripe ID of the payment or refund to look up. Not a foreign key. |
| `status` | text | No |  | Whether the message is waiting, processed or failed. |
| `attempts` | integer | No |  | How many times processing was tried. |
| `next_run_at` | timestamptz | No |  | When a worker should try next. |
| `last_error` | text | Yes |  | Last error, with private details removed. |
| `received_at` | timestamptz | No |  | When the message arrived. |
| `processed_at` | timestamptz | Yes |  | When processing finished. Empty means still to do. |

Rules:

- **Unique:** `stripe_event_id`. A repeated Stripe message is saved once.
- **Index:** `next_run_at for unprocessed rows`. Workers find due messages quickly.

### outbox_events

Outbox: our own background tasks, such as sending a receipt or a refund.

| Field | Type | Can be empty | Links to | Purpose |
| --- | --- | --- | --- | --- |
| `id` | uuid | No |  | Unique ID of this task. |
| `topic` | text | No |  | Which task to run, such as sending a receipt. |
| `dedupe_key` | text | No |  | Stops the same task being saved twice. |
| `aggregate_id` | uuid | No |  | ID of the order, refund or event the task is about. Not a foreign key. |
| `payload` | jsonb | No |  | Extra data the task needs. |
| `attempts` | integer | No |  | How many times the task was tried. |
| `available_at` | timestamptz | No |  | When a worker can next pick the task up. |
| `done_at` | timestamptz | Yes |  | When it finished. Empty means still to do. |
| `last_error` | text | Yes |  | Last error, with private details removed. |

Rules:

- **Unique:** `dedupe_key`. The same task is saved once.
- **Index:** `available_at for unfinished rows`. Workers find due tasks quickly.

## Why there is no buyer quota table

The buyer limit is counted from the orders themselves: all tickets in the buyer's `PENDING`, `CLOSING` and `CONFIRMED` orders for the event. Checkout first locks the buyer's row in `users`, so two orders of the same buyer are counted one after the other. A second table would store the same number twice, and the two could disagree.
