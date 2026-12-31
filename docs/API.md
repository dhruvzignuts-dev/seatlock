# API guide

Every address starts with `/api/v1`. Try the routes at http://localhost:8000/api/v1/docs.

## Basics

- Send and receive JSON.
- After login, send `Authorization: Bearer <access_token>`.
- Times need an offset, such as `2027-03-20T19:00:00+05:30`. Answers are in UTC.
- Money is in paise: Rs 500 is `50000`.

### Errors

Every error has the same shape:

```json
{
  "code": "CAPACITY_TOO_LOW",
  "message": "The capacity cannot be lower than the tickets already held or sold.",
  "details": { "minimum": 5 },
  "request_id": "0b9d6c0e-8a59-4d8e-9a43-5a1f0c1f7c55"
}
```

| Status | Meaning |
| --- | --- |
| 400 | The emailed token or invitation is not valid |
| 401 | Not signed in, or the login has ended |
| 403 | Signed in, but not allowed |
| 404 | Does not exist, or you may not know that it exists |
| 409 | Does not fit the current state, such as a duplicate name |
| 422 | A value is missing or not valid |
| 503 | The database cannot be reached; try again |

### Lists

Lists return 20 rows by default and at most 100:

```json
{ "items": [], "next_cursor": "WyIyMDI3..." }
```

For the next page, send `?cursor=<next_cursor>`. When `next_cursor` is `null`, you have everything.

## Routes

"Verified" means signed in with a verified email address.

### Accounts

| Route | Who | What it does |
| --- | --- | --- |
| `GET /health` | Everyone | Checks the API and the database |
| `POST /auth/signup` | Everyone | Creates an account and emails a token |
| `POST /auth/verify-email` | Token holder | Verifies the email address |
| `POST /auth/login` | Everyone | Returns an access and a refresh token |
| `POST /auth/refresh` | Refresh token holder | Returns new tokens; the old refresh token stops working |
| `POST /auth/logout` | Signed in | Ends this login |
| `POST /auth/forgot-password` | Everyone | Emails a reset token if the account exists |
| `POST /auth/reset-password` | Token holder | Sets a new password and ends every login |
| `GET /auth/me` | Signed in | Your account and your teams |

If a verification email is lost, sign up again with the same email and password. A new one is sent.

### Organizations

| Route | Who | What it does |
| --- | --- | --- |
| `POST /organizations` | Verified | Applies as an organizer; you become the owner |
| `GET /organizations/{id}` | Owner | Shows the organization |
| `PATCH /organizations/{id}` | Owner | Renames it |
| `GET /organizations/{id}/invitations` | Owner | Lists invitations |
| `POST /organizations/{id}/invitations` | Owner | Invites someone; replaces an older open invitation |
| `POST /invitations/accept` | Verified, with the invited email | Joins the team |
| `GET /organizations/{id}/members` | Owner | Lists active members |
| `PATCH /organizations/{id}/members/{member_id}` | Owner | Changes a role |
| `DELETE /organizations/{id}/members/{member_id}` | Owner | Removes a member |
| `GET /admin/organizations` | Platform admin | Lists all organizers; use `?status=PENDING` for applications |
| `PATCH /admin/organizations/{id}` | Platform admin | Approves, suspends or reactivates |

### Events

| Route | Who | What it does |
| --- | --- | --- |
| `GET /events` | Everyone | Published events, soonest first |
| `GET /events/{id}` | Everyone once published | Owners and managers also see drafts |
| `GET /organizations/{id}/events` | Owner, manager | All events of the team |
| `POST /organizations/{id}/events` | Owner, manager | Creates a draft |
| `PATCH /events/{id}` | Owner, manager | Edits allowed fields |
| `POST /events/{id}/publish` | Owner, manager | Makes the event public |
| `GET /events/{id}/ticket-types` | Everyone once published | Owners and managers also see stock details |
| `POST /events/{id}/ticket-types` | Owner, manager | Adds a ticket type |
| `PATCH /ticket-types/{id}` | Owner, manager | Changes price or capacity, or pauses sales |
| `GET /events/{id}/staff` | Owner, manager | Lists gate staff |
| `POST /events/{id}/staff` | Owner, manager | Assigns a gate staff member |
| `DELETE /events/{id}/staff/{member_id}` | Owner, manager | Ends an assignment |

## Walkthrough: from sign-up to a published event

Run `make up` and `make seed` first, then open http://localhost:8000/api/v1/docs. Each step uses "Try it out".

1. **Sign up.** `POST /auth/signup` with your own email and password. No real email is sent.
2. **Read the email** at http://localhost:8025 and copy the token.
3. **Verify.** `POST /auth/verify-email` with the token.
4. **Log in.** `POST /auth/login`, and copy `access_token`. Click **Authorize** at the top of the page and paste it.
5. **Apply.** `POST /organizations` with `{"name": "My Events"}`. The status is `PENDING`. Copy the `id`.
6. **Create a draft.** `POST /organizations/{organization_id}/events`. The example body works; if its dates have passed, change them. Copy the event `id`.
7. **Add tickets.** `POST /events/{event_id}/ticket-types`.
8. **Try to publish.** `POST /events/{event_id}/publish` answers 409 `ORGANIZATION_NOT_APPROVED`. This is correct.
9. **Approve it as the admin.** Log in as `admin@example.com` with the `SEED_PASSWORD` from `.env`, and authorize with the new token. Then `PATCH /admin/organizations/{organization_id}` with `{"status": "ACTIVE", "reason": "Checked"}`.
10. **Publish as yourself.** Authorize with your own token again and repeat step 8. Your event now appears in `GET /events`.

An access token lasts 15 minutes. If you get 401, log in again.
