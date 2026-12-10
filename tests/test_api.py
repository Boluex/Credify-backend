import json
from uuid import UUID

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from pydantic import BaseModel
from redis.exceptions import ConnectionError as RedisConnectionError
from sqlalchemy.exc import OperationalError

from app.core.errors import ApplicationError
from app.main import create_app


def test_liveness_does_not_access_dependencies(client):
    response = client.get("/api/v1/health/live")
    assert response.status_code == 200
    assert response.json() == {"status": "alive"}
    client.app.state.engine.connect.assert_not_called()
    client.app.state.redis.ping.assert_not_called()


def test_ready_requires_database_migration_and_redis(client):
    response = client.get("/api/v1/health/ready")
    assert response.status_code == 200
    assert response.json() == {"status": "ready", "checks": {"database": "ok", "redis": "ok"}}


@pytest.mark.parametrize("revisions", [[], ["old_revision"], ["0001_event_persistence", "other"]])
def test_readiness_rejects_missing_or_wrong_migration(client, revisions):
    client.app.state.engine.connect.return_value.__enter__.return_value.scalars.return_value = (
        revisions
    )
    response = client.get("/api/v1/health/ready")
    assert response.status_code == 503
    assert response.json()["checks"]["database"] == "migration_required"


def test_database_failure_does_not_leak_credentials(client, log_output):
    client.app.state.engine.connect.side_effect = OperationalError(
        "SELECT", {}, Exception("database-password-sentinel")
    )
    response = client.get("/api/v1/health/ready")
    assert response.status_code == 503
    assert response.json()["checks"]["database"] == "unavailable"
    assert "database-password-sentinel" not in response.text + log_output.getvalue()


def test_redis_failure_fails_closed(client, log_output):
    client.app.state.redis.ping.side_effect = RedisConnectionError("redis-password-sentinel")
    response = client.get("/api/v1/health/ready")
    assert response.status_code == 503
    assert response.json()["checks"]["redis"] == "unavailable"
    assert "redis-password-sentinel" not in response.text + log_output.getvalue()


def test_request_ids_are_server_generated_and_errors_are_consistent(client):
    response = client.get("/does-not-exist", headers={"X-Request-ID": "untrusted-id"})
    assert response.status_code == 404
    request_id = response.headers["X-Request-ID"]
    UUID(request_id)
    assert request_id != "untrusted-id"
    assert response.json()["error"]["request_id"] == request_id
    assert response.headers["Cache-Control"] == "no-store"
    assert response.headers["X-Content-Type-Options"] == "nosniff"


def test_cors_denies_unconfigured_origins(client):
    response = client.options(
        "/api/v1/health/live",
        headers={"Origin": "https://untrusted.test", "Access-Control-Request-Method": "POST"},
    )
    assert response.status_code == 400
    assert "access-control-allow-origin" not in response.headers


def test_cors_allows_only_configured_origin(settings):
    settings.cors_origins = ["https://frontend.test"]
    with TestClient(create_app(settings)) as client:
        response = client.get("/api/v1/health/live", headers={"Origin": "https://frontend.test"})
    assert response.headers["Access-Control-Allow-Origin"] == "https://frontend.test"
    assert "Access-Control-Allow-Credentials" not in response.headers


def test_production_does_not_expose_interactive_docs(settings):
    settings.environment = "production"
    with TestClient(create_app(settings)) as client:
        assert client.get("/docs").status_code == 404
        assert client.get("/openapi.json").status_code == 404


def test_unexpected_error_and_logs_omit_raw_input(client, log_output):
    @client.app.get("/testing/{identifier}")
    def raises_error(identifier: str):
        raise RuntimeError(f"credential-sentinel: {identifier}")

    response = client.get("/testing/identity-sentinel?token=token-sentinel")
    assert response.status_code == 500
    assert response.json()["error"]["code"] == "internal_error"
    output = response.text + "\n" + log_output.getvalue()
    for value in ("credential-sentinel", "identity-sentinel", "token-sentinel"):
        assert value not in output
    log_lines = [json.loads(line) for line in output.splitlines() if '"event"' in line]
    assert any(line.get("route") == "/testing/{identifier}" for line in log_lines)


def test_validation_omits_submitted_sensitive_input(client, log_output):
    class TestInput(BaseModel):
        identifier: int

    @client.app.post("/testing-validation")
    def validate_input(payload: TestInput):
        return {"accepted": True}

    response = client.post("/testing-validation", json={"identifier": "sensitive-input-sentinel"})
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "validation_error"
    assert "sensitive-input-sentinel" not in response.text + log_output.getvalue()


def test_application_errors_preserve_only_public_contract(client):
    @client.app.get("/testing-application-error")
    def application_error():
        raise ApplicationError("account_locked", "Account is locked.", 403)

    response = client.get("/testing-application-error")
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "account_locked"


def test_http_exception_details_are_not_echoed(client):
    @client.app.get("/testing-http-error")
    def http_error():
        raise HTTPException(401, "private-upstream-value", headers={"WWW-Authenticate": "Bearer"})

    response = client.get("/testing-http-error")
    assert response.status_code == 401
    assert response.headers["WWW-Authenticate"] == "Bearer"
    assert "private-upstream-value" not in response.text
