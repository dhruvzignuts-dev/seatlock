"""The health check, the shared error format and request IDs."""

import logging

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.exc import OperationalError

from app.core.database import get_db
from app.main import app


def test_health_check_reaches_the_database(client: TestClient) -> None:
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_database_outage_returns_503_in_the_shared_format() -> None:
    def broken_db() -> None:
        raise OperationalError("SELECT 1", {}, Exception("connection refused"))

    app.dependency_overrides[get_db] = broken_db
    try:
        response = TestClient(app).get("/api/v1/health")
    finally:
        app.dependency_overrides.clear()
    assert response.status_code == 503
    assert response.json()["code"] == "SERVICE_UNAVAILABLE"
    assert "refused" not in response.text


def test_unexpected_error_hides_the_details() -> None:
    def broken_db() -> None:
        raise RuntimeError("private detail")

    app.dependency_overrides[get_db] = broken_db
    try:
        response = TestClient(app, raise_server_exceptions=False).get("/api/v1/health")
    finally:
        app.dependency_overrides.clear()
    assert response.status_code == 500
    assert "private detail" not in response.text
    assert response.headers["X-Request-ID"] == response.json()["request_id"]


def test_unknown_address_uses_the_shared_error_format(client: TestClient) -> None:
    response = client.get("/does-not-exist")
    assert response.status_code == 404
    assert set(response.json()) == {"code", "message", "details", "request_id"}


def test_safe_request_id_is_kept_and_unsafe_one_is_replaced(client: TestClient) -> None:
    kept = client.get("/health", headers={"X-Request-ID": "my-request-123"})
    assert kept.headers["X-Request-ID"] == "my-request-123"
    replaced = client.get("/health", headers={"X-Request-ID": "bad id with spaces"})
    assert replaced.headers["X-Request-ID"] != "bad id with spaces"


def test_invalid_input_never_repeats_the_submitted_value(client: TestClient) -> None:
    response = client.post("/auth/signup", json={"email": "riya@example.com", "password": "secret"})
    assert response.status_code == 422
    assert response.json()["details"][0]["field"] == "body.password"
    assert "secret" not in response.text


def test_logs_do_not_contain_query_strings(
    client: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.INFO, logger="seatlock.access"):
        client.get("/health?token=very-private")
    record = next(r for r in caplog.records if r.name == "seatlock.access")
    assert record.path == "/api/v1/health"
    assert "very-private" not in str(record.__dict__)
