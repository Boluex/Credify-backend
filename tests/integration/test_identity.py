import hashlib
import json
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from threading import Barrier

import pytest
from redis.exceptions import ConnectionError as RedisConnectionError
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.core.errors import ApplicationError
from app.database.models import OutboxEvent
from app.modules.identity.models import AuthSession, User
from app.modules.identity.passwords import PasswordSecurity
from app.modules.identity.schemas import RegistrationRequest
from app.modules.identity.service import register_user

pytestmark = pytest.mark.integration


def sign_in(api, payload):
    assert api.post("/api/v1/auth/register", json=payload).status_code == 201
    response = api.post("/api/v1/auth/login", json={k: payload[k] for k in ["contact", "password"]})
    assert response.status_code == 200
    return response.json()["access_token"]


def test_registration_is_private_unverified_and_has_atomic_event(identity_api):
    api, payload, engine, stream = identity_api
    response = api.post("/api/v1/auth/register", json=payload)
    assert response.status_code == 201
    body = response.json()
    assert body["tier"] == 0
    assert body["contact_verified"] is False
    assert body["role"] == "customer"
    assert "password_hash" not in body
    with Session(engine) as session:
        user = session.scalar(select(User))
        assert user.password_hash.startswith("$argon2id$")
        assert user.password_hash != payload["password"]
        events = list(session.scalars(select(OutboxEvent)))
        assert len(events) == 1
        assert events[0].event_type == "identity.registered"
        assert events[0].payload == {"contact_kind": "email"}
        assert payload["contact"] not in json.dumps(events[0].payload)
    assert payload["contact"] not in stream.getvalue()
    assert payload["password"] not in stream.getvalue() + response.text


def test_normalized_duplicate_registration_has_no_second_event(identity_api):
    api, payload, engine, _ = identity_api
    assert api.post("/api/v1/auth/register", json=payload).status_code == 201
    response = api.post(
        "/api/v1/auth/register", json={**payload, "contact": payload["contact"].upper()}
    )
    assert response.status_code == 409
    with Session(engine) as session:
        assert session.scalar(select(func.count()).select_from(User)) == 1
        assert session.scalar(select(func.count()).select_from(OutboxEvent)) == 1


def test_phone_aliases_are_the_same_unverified_contact(identity_api):
    api, payload, _, _ = identity_api
    response = api.post("/api/v1/auth/register", json={**payload, "contact": "08031234567"})
    assert response.status_code == 201
    assert response.json()["contact"] == "+2348031234567"
    assert response.json()["contact_kind"] == "phone"
    assert response.json()["contact_verified"] is False
    assert (
        api.post("/api/v1/auth/register", json={**payload, "contact": "+2348031234567"}).status_code
        == 409
    )


def test_login_has_generic_failures_for_missing_user_and_wrong_password(identity_api):
    api, payload, engine, _ = identity_api
    assert api.post("/api/v1/auth/register", json=payload).status_code == 201
    wrong = api.post(
        "/api/v1/auth/login", json={"contact": payload["contact"], "password": "wrong"}
    )
    missing = api.post(
        "/api/v1/auth/login", json={"contact": "absent@example.com", "password": "wrong"}
    )
    assert wrong.status_code == missing.status_code == 401
    assert wrong.json()["error"]["message"] == missing.json()["error"]["message"]
    assert wrong.json()["error"]["code"] == missing.json()["error"]["code"] == "invalid_credentials"
    with Session(engine) as session:
        assert session.scalar(select(func.count()).select_from(AuthSession)) == 0


def test_access_token_is_hashed_expiring_and_revocable(identity_api):
    api, payload, engine, stream = identity_api
    token = sign_in(api, payload)
    headers = {"Authorization": f"Bearer {token}"}
    assert api.get("/api/v1/me", headers=headers).json()["contact"] == payload["contact"]
    with Session(engine) as session:
        credential = session.scalar(select(AuthSession))
        assert credential.token_hash == hashlib.sha256(token.encode()).hexdigest()
        assert token != credential.token_hash
        assert (
            datetime.now(UTC) < credential.expires_at <= datetime.now(UTC) + timedelta(minutes=15)
        )
    assert api.post("/api/v1/auth/logout", headers=headers).status_code == 204
    assert api.get("/api/v1/me", headers=headers).status_code == 401
    with Session(engine) as session:
        assert session.scalar(select(AuthSession)).revoked_at is not None
        events = list(session.scalars(select(OutboxEvent)))
        assert {event.event_type for event in events} == {
            "identity.registered",
            "identity.session_started",
            "identity.session_ended",
        }
        assert token not in json.dumps([event.payload for event in events])
    assert token not in stream.getvalue()


def test_emergency_lock_revokes_all_sessions_and_blocks_login_refresh(identity_api):
    api, payload, engine, stream = identity_api
    first = sign_in(api, payload)
    second_login = api.post(
        "/api/v1/auth/login",
        json={"contact": payload["contact"], "password": payload["password"]},
    ).json()
    second = second_login["access_token"]
    route = "/api/v1/me/emergency-lock"
    wrong = api.post(
        route,
        headers={"Authorization": f"Bearer {first}"},
        json={"password": "wrong"},
    )
    assert wrong.status_code == 401
    with Session(engine) as session:
        assert session.scalar(select(User)).is_locked is False
        assert all(row.revoked_at is None for row in session.scalars(select(AuthSession)))

    locked = api.post(
        route,
        headers={"Authorization": f"Bearer {first}"},
        json={"password": payload["password"]},
    )
    assert locked.status_code == 204
    for token in (first, second):
        assert (
            api.get("/api/v1/me", headers={"Authorization": f"Bearer {token}"}).status_code == 401
        )
    assert (
        api.post(
            "/api/v1/auth/refresh", json={"refresh_token": second_login["refresh_token"]}
        ).status_code
        == 401
    )
    assert (
        api.post(
            "/api/v1/auth/login",
            json={"contact": payload["contact"], "password": payload["password"]},
        ).status_code
        == 401
    )
    with Session(engine) as session:
        assert session.scalar(select(User)).is_locked is True
        assert all(row.revoked_at is not None for row in session.scalars(select(AuthSession)))
        events = list(
            session.scalars(
                select(OutboxEvent).where(
                    OutboxEvent.event_type == "identity.emergency_lock_activated"
                )
            )
        )
        assert len(events) == 1
        assert events[0].payload == {}
    assert payload["password"] not in stream.getvalue()


@pytest.mark.parametrize("state", ["is_active", "is_locked"])
def test_disabled_or_locked_account_cannot_login(identity_api, state):
    api, payload, engine, _ = identity_api
    assert api.post("/api/v1/auth/register", json=payload).status_code == 201
    with engine.begin() as connection:
        connection.execute(update(User).values(**{state: state == "is_locked"}))
    response = api.post("/api/v1/auth/login", json={k: payload[k] for k in ["contact", "password"]})
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "invalid_credentials"


@pytest.mark.parametrize("state", ["is_active", "is_locked"])
def test_bearer_authorization_rechecks_durable_account_state(identity_api, state):
    api, payload, engine, _ = identity_api
    token = sign_in(api, payload)
    with engine.begin() as connection:
        connection.execute(update(User).values(**{state: state == "is_locked"}))
    assert api.get("/api/v1/me", headers={"Authorization": f"Bearer {token}"}).status_code == 401


def test_expired_token_is_rejected(identity_api):
    api, payload, engine, _ = identity_api
    token = sign_in(api, payload)
    with engine.begin() as connection:
        connection.execute(
            update(AuthSession).values(expires_at=datetime.now(UTC) - timedelta(seconds=1))
        )
    assert api.get("/api/v1/me", headers={"Authorization": f"Bearer {token}"}).status_code == 401


@pytest.mark.parametrize(
    "headers", [{}, {"Authorization": "Bearer invalid"}, {"Authorization": "Basic ignored"}]
)
def test_missing_or_malformed_bearer_is_denied(identity_api, headers):
    api, _, _, _ = identity_api
    assert api.get("/api/v1/me", headers=headers).status_code == 401


def test_registration_cannot_choose_privileged_fields(identity_api):
    api, payload, engine, _ = identity_api
    response = api.post("/api/v1/auth/register", json={**payload, "role": "admin", "tier": 3})
    assert response.status_code == 422
    with Session(engine) as session:
        assert session.scalar(select(func.count()).select_from(User)) == 0


def test_login_rate_limit_and_expiry_use_real_redis(identity_api):
    api, payload, _, _ = identity_api
    api.app.state.settings.auth_contact_attempts = 2
    request = {"contact": payload["contact"], "password": "wrong"}
    assert api.post("/api/v1/auth/login", json=request).status_code == 401
    assert api.post("/api/v1/auth/login", json=request).status_code == 401
    assert api.post("/api/v1/auth/login", json=request).status_code == 429
    digest = hashlib.sha256(payload["contact"].encode()).hexdigest()
    key = f"credify:auth:login:contact:{digest}"
    assert 0 < api.app.state.redis.ttl(key) <= 60
    assert payload["contact"] not in key


def test_untrusted_forwarding_header_does_not_bypass_peer_limit(identity_api):
    api, _, _, _ = identity_api
    api.app.state.settings.auth_ip_attempts = 1
    assert (
        api.post(
            "/api/v1/auth/login", json={"contact": "absent1@example.com", "password": "wrong"}
        ).status_code
        == 401
    )
    response = api.post(
        "/api/v1/auth/login",
        json={"contact": "absent2@example.com", "password": "wrong"},
        headers={"X-Forwarded-For": "192.0.2.5"},
    )
    assert response.status_code == 429


def test_redis_outage_prevents_new_identity_and_sessions(identity_api, monkeypatch):
    api, payload, engine, _ = identity_api

    def unavailable(*args, **kwargs):
        raise RedisConnectionError("secret-upstream-value")

    monkeypatch.setattr(api.app.state.redis, "eval", unavailable)
    response = api.post("/api/v1/auth/register", json=payload)
    assert response.status_code == 503
    assert "secret-upstream-value" not in response.text
    with Session(engine) as session:
        assert session.scalar(select(func.count()).select_from(User)) == 0


def test_registration_and_event_roll_back_together(identity_api, monkeypatch):
    api, payload, engine, _ = identity_api

    def fail(*args, **kwargs):
        raise RuntimeError("synthetic outbox write failure")

    monkeypatch.setattr("app.modules.identity.service.identity_event", fail)
    assert api.post("/api/v1/auth/register", json=payload).status_code == 500
    with Session(engine) as session:
        assert session.scalar(select(func.count()).select_from(User)) == 0
        assert session.scalar(select(func.count()).select_from(OutboxEvent)) == 0


def test_concurrent_registration_is_unique_and_atomic(database):
    engine, _ = database
    passwords = PasswordSecurity()
    request = RegistrationRequest(
        full_name="Concurrent Learner",
        contact="race@example.com",
        password="a concurrent synthetic passphrase",
    )
    barrier = Barrier(2)

    def register():
        barrier.wait(timeout=5)
        with Session(engine, expire_on_commit=False) as session:
            try:
                register_user(session, request, passwords)
                return "created"
            except ApplicationError as exc:
                return exc.code

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(register), pool.submit(register)]
        results = [future.result(timeout=15) for future in futures]
    assert sorted(results) == ["created", "registration_conflict"]
    with Session(engine) as session:
        assert session.scalar(select(func.count()).select_from(User)) == 1
        assert session.scalar(select(func.count()).select_from(OutboxEvent)) == 1
