# SeatLock

SeatLock is a backend for selling event tickets and checking them at the gate. Its main promise: **the same ticket stock is never sold twice, even when many people buy at the same moment.**

Built with Python 3.13, FastAPI, PostgreSQL, Redis and Celery.

## What works today

| Step | Part | Status |
| --- | --- | --- |
| 1 | Project setup, all 21 database tables, health check, tests | Done |
| 2 | Accounts: sign-up, email verification, JWT login, refresh, password reset | Done |
| 3 | Organizers: teams, invitations, approval, events, ticket types, gate staff | Done |
| 4–9 | Orders, payments, gate check-in, refunds, waiting queue, reports, final checks | Not started |

The tables for steps 4–9 already exist, but nothing uses them yet.

## Start it

You need [Docker Desktop](https://www.docker.com/products/docker-desktop/) (open it first), Python 3 and `make`.

```bash
make up
```

The first start takes a few minutes. It creates a private `.env` file with random secrets, creates the tables and starts everything. Then add sample data:

```bash
make seed
```

| Open | What it is |
| --- | --- |
| http://localhost:8000/api/v1/docs | Try every API route in the browser |
| http://localhost:8025 | Test inbox: every email SeatLock sends lands here |

To sign in, use `owner@example.com` with the `SEED_PASSWORD` from your `.env` file. The other sample accounts are `admin`, `manager`, `finance`, `gate` and `buyer`, all at `@example.com`. [docs/API.md](docs/API.md) has a full walkthrough.

## Run the tests

You need [uv](https://docs.astral.sh/uv/), which installs the exact library versions. The project must be running, because the tests use its PostgreSQL. They use a separate database, so your data is safe.

```bash
make install
```

```bash
make check
```

## Everyday commands

| Command | What it does |
| --- | --- |
| `make up` | Build and start everything. Run it again after changing code |
| `make down` | Stop everything. Your data is kept |
| `make logs` | Follow the logs |
| `make test` | Run the tests |
| `make format` | Fix code style |
| `make check` | Style check and tests, the same as GitHub runs |
| `make migration name="..."` | Create a migration after changing a table |
| `make migrate` | Apply migrations to the running database |

## Folders

```text
app/
  main.py            Creates the API
  worker.py          Background jobs and their schedule
  models.py          Imports every table in one place
  core/              Shared tools: settings, database, security, errors, logs, paging
  modules/           One folder per business area
    accounts/        Sign-up, login, sessions
    organizations/   Teams, invitations, approval, team permissions
    events/          Events, ticket types, gate staff
    jobs/            The outbox, which makes background tasks reliable
    audit/           Permanent history of important actions
    orders/ payments/ tickets/ support/    Tables only, for later steps
migrations/          Database changes, in order
scripts/             create_env.py and seed.py
tests/               Automated tests
docs/                The guides below
```

## Guides

- [Architecture](docs/ARCHITECTURE.md): how the code works, with one request explained line by line. Start here.
- [API](docs/API.md): every route, who may use it, and a walkthrough.
- [Database](docs/DATABASE.md): every table, field and protection rule.
- [Coding rules](docs/CODING_RULES.md): how we write code here, and why.
- [CLAUDE.md](CLAUDE.md): short instructions for AI coding assistants.

## If something goes wrong

| Problem | Solution |
| --- | --- |
| `Cannot connect to the Docker daemon` | Open Docker Desktop and wait until it is running |
| `port is already allocated` or `address already in use` | For PostgreSQL, change `POSTGRES_PORT` in `.env`. For another port, change its number in `docker-compose.yml` |
| `password authentication failed` | `.env` was created again after the database. Restore the old `.env`, or erase the local database with `docker compose down --volumes` (this deletes your local data) |
| No email arrives | Look in http://localhost:8025, then check `make logs` |
