"""Sign-up, email verification, login, refresh, logout and password reset."""

import time
import uuid
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor

import jwt
import pytest
from fastapi.testclient import TestClient
from httpx import Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core import security
from app.core.config import get_settings
from app.modules.accounts import service
from app.modules.accounts.models import RefreshSession, User, UserStatus, UserToken
from app.modules.audit.models import AuditLog
from app.modules.jobs.models import OutboxEvent
from tests.conftest import Email, FakeClock
from tests.world import PASSWORD, World

RunWorker = Callable[[], int]


def sign_up(client: TestClient, email: str = "riya@example.com") -> Response:
    return client.post("/auth/signup", json={"email": email, "password": PASSWORD})


def log_in(client: TestClient, password: str = PASSWORD) -> Response:
    return client.post("/auth/login", json={"email": "riya@example.com", "password": password})


def read_me(client: TestClient, access_token: str) -> Response:
    return client.get("/auth/me", headers={"Authorization": f"Bearer {access_token}"})


def refresh(client: TestClient, refresh_token: str) -> Response:
    return client.post("/auth/refresh", json={"refresh_token": refresh_token})


# ---- Sign-up and verification ----


def test_sign_up_verify_and_read_my_account(
    client: TestClient, run_worker: RunWorker, mailbox: list[Email]
) -> None:
    created = sign_up(client, "  Riya@Example.COM ")
    assert created.status_code == 201
    assert created.json()["email"] == "riya@example.com"
    assert "password" not in created.text

    run_worker()
    assert mailbox[0].to == "riya@example.com"
    verified = client.post("/auth/verify-email", json={"token": mailbox[0].token})
    assert verified.status_code == 200

    account = read_me(client, log_in(client).json()["access_token"]).json()
    assert account["verified_at"] is not None
    assert account["platform_role"] == "USER"
    assert account["memberships"] == []


def test_secrets_are_stored_only_as_hashes(
    client: TestClient, db: Session, run_worker: RunWorker, mailbox: list[Email]
) -> None:
    sign_up(client)
    run_worker()
    tokens = log_in(client).json()

    user = db.scalars(select(User)).one()
    assert user.password_hash.startswith("$argon2id$")
    assert db.scalars(select(UserToken)).one().token_hash != mailbox[0].token
    assert db.scalars(select(RefreshSession)).one().token_hash != tokens["refresh_token"]
    assert mailbox[0].token not in str(db.scalars(select(OutboxEvent)).one().__dict__)


def test_email_can_be_registered_once(client: TestClient, world: World) -> None:
    world.person("riya")
    response = sign_up(client, "RIYA@example.com")
    assert response.status_code == 409
    assert response.json()["code"] == "EMAIL_ALREADY_REGISTERED"


def test_signing_up_again_before_verifying_sends_a_new_email(
    client: TestClient, run_worker: RunWorker, mailbox: list[Email], fake_clock: FakeClock
) -> None:
    first = sign_up(client)
    run_worker()
    fake_clock.move_forward(hours=25)  # The first token has expired.
    again = sign_up(client)
    run_worker()

    assert again.json()["id"] == first.json()["id"]
    expired = client.post("/auth/verify-email", json={"token": mailbox[0].token})
    assert expired.json()["code"] == "INVALID_TOKEN"
    assert client.post("/auth/verify-email", json={"token": mailbox[1].token}).status_code == 200


def test_two_sign_ups_at_once_create_one_account(client: TestClient, db: Session) -> None:
    with ThreadPoolExecutor(4) as pool:
        codes = list(pool.map(lambda _: sign_up(client).status_code, range(4)))
    assert set(codes) <= {201, 409}
    assert 201 in codes
    assert len(db.scalars(select(User)).all()) == 1


def test_verification_token_works_once(
    client: TestClient, run_worker: RunWorker, mailbox: list[Email]
) -> None:
    sign_up(client)
    run_worker()
    body = {"token": mailbox[0].token}
    assert client.post("/auth/verify-email", json=body).status_code == 200
    assert client.post("/auth/verify-email", json=body).status_code == 400


@pytest.mark.parametrize(
    "body",
    [
        {"email": "not-an-email", "password": PASSWORD},
        {"email": "riya@example.com", "password": "too-short"},
        {"email": "riya@example.com", "password": "x" * 129},
        {"email": "riya@example.com", "password": PASSWORD, "platform_role": "ADMIN"},
    ],
)
def test_bad_sign_up_is_refused(client: TestClient, body: dict[str, str]) -> None:
    assert client.post("/auth/signup", json=body).status_code == 422


# ---- Login ----


def test_login_gives_the_same_answer_for_every_failure(
    client: TestClient, world: World, db: Session
) -> None:
    unknown = log_in(client).json()
    person = world.person("riya")
    wrong_password = log_in(client, "wrong-password").json()
    person.user.status = UserStatus.DISABLED
    db.commit()
    disabled = log_in(client).json()

    answers = [(a["code"], a["message"]) for a in (unknown, wrong_password, disabled)]
    assert answers == [answers[0]] * 3
    assert answers[0][0] == "INVALID_LOGIN"


def test_missing_changed_or_expired_token_is_refused(
    client: TestClient, world: World, fake_clock: FakeClock
) -> None:
    person = world.person("riya")
    missing = client.get("/auth/me")
    assert missing.status_code == 401
    assert missing.headers["WWW-Authenticate"] == "Bearer"
    assert read_me(client, person.token[:-3] + "abc").status_code == 401

    fake_clock.move_forward(minutes=14)
    assert person.get("/auth/me").status_code == 200
    fake_clock.move_forward(minutes=2)
    assert person.get("/auth/me").status_code == 401


def test_forged_tokens_are_refused(client: TestClient, world: World) -> None:
    person = world.person("riya")
    claims = jwt.decode(person.token, options={"verify_signature": False})
    wrong_key = jwt.encode(claims, "another-secret-that-is-long-enough", algorithm="HS256")
    no_signature = jwt.encode(claims, "", algorithm="none")
    other_session = security.create_access_token(person.user.id, uuid.uuid4())
    for forged in (wrong_key, no_signature, other_session, "not.a.token"):
        assert read_me(client, forged).status_code == 401


def test_token_does_not_contain_private_data(world: World) -> None:
    person = world.person("riya")
    claims = jwt.decode(
        person.token, get_settings().jwt_secret, algorithms=["HS256"], issuer="seatlock"
    )
    assert set(claims) == {"iss", "sub", "sid", "iat", "exp"}


def test_disabled_account_loses_access_immediately(world: World, db: Session) -> None:
    person = world.person("riya")
    person.user.status = UserStatus.DISABLED
    db.commit()
    assert person.get("/auth/me").status_code == 401


# ---- Refresh and logout ----


def test_refresh_gives_new_tokens(client: TestClient, world: World) -> None:
    world.person("riya")
    first = log_in(client).json()
    second = refresh(client, first["refresh_token"]).json()
    assert second["refresh_token"] != first["refresh_token"]
    assert read_me(client, second["access_token"]).status_code == 200


def test_reusing_an_old_refresh_token_ends_the_login(
    client: TestClient, world: World, db: Session
) -> None:
    world.person("riya")
    first = log_in(client).json()
    second = refresh(client, first["refresh_token"]).json()

    assert refresh(client, first["refresh_token"]).status_code == 401
    assert refresh(client, second["refresh_token"]).status_code == 401
    assert read_me(client, second["access_token"]).status_code == 401
    actions = db.scalars(select(AuditLog.action)).all()
    assert "REUSED_REFRESH_TOKEN" in actions


def test_one_refresh_token_used_by_many_requests_works_once(
    client: TestClient, world: World
) -> None:
    world.person("riya")
    token = log_in(client).json()["refresh_token"]
    with ThreadPoolExecutor(5) as pool:
        codes = list(pool.map(lambda _: refresh(client, token).status_code, range(5)))
    assert sorted(codes) == [200, 401, 401, 401, 401]


def test_login_ends_after_seven_days_even_with_refreshes(
    client: TestClient, world: World, fake_clock: FakeClock
) -> None:
    world.person("riya")
    token = log_in(client).json()["refresh_token"]
    for _ in range(6):
        fake_clock.move_forward(days=1)
        token = refresh(client, token).json()["refresh_token"]
    fake_clock.move_forward(days=1)
    assert refresh(client, token).status_code == 401


def test_logout_stops_only_this_login_immediately(client: TestClient, world: World) -> None:
    laptop = world.person("riya")
    phone = log_in(client).json()
    assert laptop.post("/auth/logout").status_code == 204
    assert laptop.get("/auth/me").status_code == 401
    assert read_me(client, phone["access_token"]).status_code == 200


# ---- Password reset ----


def test_forgot_password_does_not_reveal_accounts(
    client: TestClient, world: World, run_worker: RunWorker, mailbox: list[Email]
) -> None:
    world.person("riya")
    known = client.post("/auth/forgot-password", json={"email": "riya@example.com"})
    unknown = client.post("/auth/forgot-password", json={"email": "nobody@example.com"})
    assert (known.status_code, known.json()) == (unknown.status_code, unknown.json())
    run_worker()
    assert [email.to for email in mailbox] == ["riya@example.com"]


def test_password_reset_ends_every_session(
    client: TestClient, world: World, run_worker: RunWorker, mailbox: list[Email]
) -> None:
    person = world.person("riya")
    other_login = log_in(client).json()
    client.post("/auth/forgot-password", json={"email": "riya@example.com"})
    run_worker()

    body = {"token": mailbox[0].token, "new_password": "a-completely-new-password"}
    assert client.post("/auth/reset-password", json=body).status_code == 200
    assert client.post("/auth/reset-password", json=body).status_code == 400  # Works once.

    assert person.get("/auth/me").status_code == 401
    assert refresh(client, other_login["refresh_token"]).status_code == 401
    assert log_in(client).status_code == 401
    assert log_in(client, "a-completely-new-password").status_code == 200


def test_reset_token_expires(
    client: TestClient,
    world: World,
    run_worker: RunWorker,
    mailbox: list[Email],
    fake_clock: FakeClock,
) -> None:
    world.person("riya")
    client.post("/auth/forgot-password", json={"email": "riya@example.com"})
    run_worker()
    fake_clock.move_forward(minutes=30)
    body = {"token": mailbox[0].token, "new_password": "a-completely-new-password"}
    assert client.post("/auth/reset-password", json=body).status_code == 400


def test_each_token_works_only_for_its_own_purpose(
    client: TestClient, run_worker: RunWorker, mailbox: list[Email]
) -> None:
    sign_up(client)
    client.post("/auth/forgot-password", json={"email": "riya@example.com"})
    run_worker()
    tokens = {email.subject: email.token for email in mailbox}
    verify_token = tokens["Verify your SeatLock email"]
    reset_token = tokens["Reset your SeatLock password"]

    assert client.post("/auth/verify-email", json={"token": reset_token}).status_code == 400
    wrong = {"token": verify_token, "new_password": "a-completely-new-password"}
    assert client.post("/auth/reset-password", json=wrong).status_code == 400


def test_reset_also_ends_a_session_that_is_being_refreshed(
    client: TestClient, world: World, db: Session, run_worker: RunWorker, mailbox: list[Email]
) -> None:
    """The reset must wait for the refresh, and then end the new session too."""
    world.person("riya")
    login = log_in(client).json()
    client.post("/auth/forgot-password", json={"email": "riya@example.com"})
    run_worker()

    # Stop a refresh just before it commits: its new session exists but nobody can see it yet.
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(db, "commit", db.flush)
        tokens = service.refresh_login(db, login["refresh_token"])

    body = {"token": mailbox[0].token, "new_password": "a-completely-new-password"}
    with ThreadPoolExecutor(1) as pool:
        reset = pool.submit(client.post, "/auth/reset-password", json=body)
        time.sleep(0.5)  # Give the reset time to reach the lock.
        assert not reset.done()
        db.commit()  # Now the refresh finishes, and the reset continues.
        assert reset.result(timeout=5).status_code == 200

    assert read_me(client, tokens.access_token).status_code == 401
    assert refresh(client, tokens.refresh_token).status_code == 401
