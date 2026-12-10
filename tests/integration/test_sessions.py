import hashlib
import json
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from threading import Barrier
from uuid import UUID, uuid4

import pytest
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.errors import ApplicationError
from app.database.models import OutboxEvent
from app.modules.identity.models import AuthSession, Device, RefreshCredential, User
from app.modules.identity.sessions import refresh_session

pytestmark = pytest.mark.integration


def login(api, payload, **extra):
    response = api.post(
        "/api/v1/auth/login",
        json={
            "contact": payload["contact"],
            "password": payload["password"],
            **extra,
        },
    )
    assert response.status_code == 200
    return response.json()


def register_and_login(api, payload):
    assert api.post("/api/v1/auth/register", json=payload).status_code == 201
    return login(api, payload)


def authorization(pair):
    return {"Authorization": "Bearer " + pair["access_token"]}


def refresh(api, pair):
    return api.post("/api/v1/auth/refresh", json={"refresh_token": pair["refresh_token"]})


def test_refresh_rotates_both_tokens_and_retains_absolute_expiry(identity_api):
    api, payload, engine, stream = identity_api
    original = register_and_login(api, payload)
    with Session(engine) as session:
        before = session.get(AuthSession, UUID(original["session_id"])).refresh_expires_at
    response = refresh(api, original)
    assert response.status_code == 200
    rotated = response.json()
    assert rotated["access_token"] != original["access_token"]
    assert rotated["refresh_token"] != original["refresh_token"]
    assert rotated["session_id"] == original["session_id"]
    assert api.get("/api/v1/me", headers=authorization(original)).status_code == 401
    assert api.get("/api/v1/me", headers=authorization(rotated)).status_code == 200
    with Session(engine) as session:
        family = session.get(AuthSession, UUID(original["session_id"]))
        assert family.refresh_expires_at == before
        credentials = list(session.scalars(select(RefreshCredential)))
        assert len(credentials) == 2
        assert sum(row.consumed_at is None for row in credentials) == 1
        assert hashlib.sha256(rotated["refresh_token"].encode()).hexdigest() in [
            row.token_hash for row in credentials
        ]
        event_payloads = json.dumps(
            [event.payload for event in session.scalars(select(OutboxEvent))]
        )
    for secret in [original["refresh_token"], rotated["refresh_token"], rotated["access_token"]]:
        assert secret not in event_payloads + stream.getvalue()


def test_consumed_token_replay_durably_revokes_family(identity_api):
    api, payload, engine, _ = identity_api
    original = register_and_login(api, payload)
    rotated = refresh(api, original).json()
    assert refresh(api, original).status_code == 401
    assert api.get("/api/v1/me", headers=authorization(rotated)).status_code == 401
    assert refresh(api, rotated).status_code == 401
    with Session(engine) as session:
        assert session.get(AuthSession, UUID(original["session_id"])).revoked_at is not None
        events = list(
            session.scalars(
                select(OutboxEvent).where(OutboxEvent.event_type == "security.refresh_reuse")
            )
        )
        assert len(events) == 1


def test_logout_blocks_refresh_as_well_as_access(identity_api):
    api, payload, _, _ = identity_api
    pair = register_and_login(api, payload)
    assert api.post("/api/v1/auth/logout", headers=authorization(pair)).status_code == 204
    assert refresh(api, pair).status_code == 401


def test_refresh_after_access_expiry_is_valid_within_family_lifetime(identity_api):
    api, payload, engine, _ = identity_api
    pair = register_and_login(api, payload)
    with engine.begin() as connection:
        connection.execute(
            update(AuthSession).values(expires_at=datetime.now(UTC) - timedelta(seconds=1))
        )
    assert api.get("/api/v1/me", headers=authorization(pair)).status_code == 401
    assert refresh(api, pair).status_code == 200


@pytest.mark.parametrize("state", ["expired", "locked", "inactive"])
def test_refresh_rejects_expired_or_restricted_accounts(identity_api, state):
    api, payload, engine, _ = identity_api
    pair = register_and_login(api, payload)
    with engine.begin() as connection:
        if state == "expired":
            connection.execute(
                update(AuthSession).values(
                    refresh_expires_at=datetime.now(UTC) - timedelta(seconds=1)
                )
            )
        else:
            connection.execute(
                update(User).values(
                    **({"is_locked": True} if state == "locked" else {"is_active": False})
                )
            )
    assert refresh(api, pair).status_code == 401


def test_unknown_refresh_is_generic_and_creates_no_credentials(identity_api):
    api, _, engine, _ = identity_api
    response = api.post("/api/v1/auth/refresh", json={"refresh_token": "cr_" + "A" * 43})
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "invalid_session"
    with Session(engine) as session:
        assert session.scalar(select(func.count()).select_from(RefreshCredential)) == 0


def test_simultaneous_refresh_enforces_single_use_and_reuse_revocation(identity_api):
    api, payload, engine, _ = identity_api
    pair = register_and_login(api, payload)
    barrier = Barrier(2)

    def execute():
        barrier.wait(timeout=5)
        with Session(engine, expire_on_commit=False) as session:
            try:
                return refresh_session(session, pair["refresh_token"], 15)
            except ApplicationError as exc:
                return exc.code

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(execute), pool.submit(execute)]
        results = [future.result(timeout=15) for future in futures]
    assert sum(value == "invalid_session" for value in results if isinstance(value, str)) == 1
    with Session(engine) as session:
        assert session.get(AuthSession, UUID(pair["session_id"])).revoked_at is not None
        assert session.scalar(select(func.count()).select_from(RefreshCredential)) == 2


def test_device_registration_is_owned_untrusted_and_omits_label_from_events(identity_api):
    api, payload, engine, _ = identity_api
    pair = register_and_login(api, payload)
    response = api.post(
        "/api/v1/devices",
        json={"label": "Synthetic personal device", "platform": "android"},
        headers=authorization(pair),
    )
    assert response.status_code == 201
    device = response.json()
    assert device["is_trusted"] is False
    assert api.get("/api/v1/devices", headers=authorization(pair)).json()[0]["id"] == device["id"]
    with Session(engine) as session:
        event = session.scalar(
            select(OutboxEvent).where(OutboxEvent.event_type == "device.registered")
        )
        assert event.payload == {"device_id": device["id"]}
        assert "Synthetic personal device" not in json.dumps(event.payload)


def test_device_revocation_blocks_linked_access_refresh_and_new_login(identity_api):
    api, payload, _, _ = identity_api
    control = register_and_login(api, payload)
    device = api.post(
        "/api/v1/devices",
        json={"label": "Synthetic device", "platform": "web"},
        headers=authorization(control),
    ).json()
    bound = login(api, payload, device_id=device["id"])
    assert (
        api.delete(f"/api/v1/devices/{device['id']}", headers=authorization(control)).status_code
        == 204
    )
    assert api.get("/api/v1/me", headers=authorization(bound)).status_code == 401
    assert refresh(api, bound).status_code == 401
    denied = api.post(
        "/api/v1/auth/login",
        json={
            "contact": payload["contact"],
            "password": payload["password"],
            "device_id": device["id"],
        },
    )
    assert denied.status_code == 401
    assert api.get("/api/v1/me", headers=authorization(control)).status_code == 200


def test_cross_user_device_and_session_operations_are_denied(identity_api):
    api, payload, _, _ = identity_api
    alice = register_and_login(api, payload)
    device = api.post(
        "/api/v1/devices",
        json={"label": "Alice device", "platform": "ios"},
        headers=authorization(alice),
    ).json()
    bob_payload = {**payload, "contact": f"bob-{uuid4().hex}@example.com"}
    bob = register_and_login(api, bob_payload)
    assert api.get("/api/v1/devices", headers=authorization(bob)).json() == []
    assert (
        api.delete(f"/api/v1/devices/{device['id']}", headers=authorization(bob)).status_code == 404
    )
    assert (
        api.delete(
            f"/api/v1/auth/sessions/{alice['session_id']}", headers=authorization(bob)
        ).status_code
        == 404
    )
    denied = api.post(
        "/api/v1/auth/login",
        json={
            "contact": bob_payload["contact"],
            "password": bob_payload["password"],
            "device_id": device["id"],
        },
    )
    assert denied.status_code == 401
    sessions = api.get("/api/v1/auth/sessions", headers=authorization(bob)).json()
    assert all(row["id"] != alice["session_id"] for row in sessions)
    assert all("token_hash" not in row for row in sessions)


def test_database_prevents_cross_owner_device_binding(identity_api):
    api, payload, engine, _ = identity_api
    alice = register_and_login(api, payload)
    device = api.post(
        "/api/v1/devices",
        json={"label": "Alice", "platform": "other"},
        headers=authorization(alice),
    ).json()
    bob = register_and_login(api, {**payload, "contact": f"bob-{uuid4().hex}@example.com"})
    with pytest.raises(IntegrityError), Session(engine) as session, session.begin():
        session.add(
            AuthSession(
                user_id=UUID(bob["user"]["id"]),
                device_id=UUID(device["id"]),
                token_hash="b" * 64,
                expires_at=datetime.now(UTC) + timedelta(minutes=5),
            )
        )
        session.flush()


def test_current_session_listing_and_owner_revocation(identity_api):
    api, payload, _, _ = identity_api
    control = register_and_login(api, payload)
    second = login(api, payload)
    rows = api.get("/api/v1/auth/sessions", headers=authorization(control)).json()
    assert {row["id"] for row in rows} == {control["session_id"], second["session_id"]}
    assert (
        api.delete(
            f"/api/v1/auth/sessions/{second['session_id']}", headers=authorization(control)
        ).status_code
        == 204
    )
    assert refresh(api, second).status_code == 401
    assert api.get("/api/v1/me", headers=authorization(control)).status_code == 200


@pytest.mark.parametrize("extra", [{"is_trusted": True}, {"user_id": str(uuid4())}])
def test_client_cannot_grant_device_trust_or_choose_owner(identity_api, extra):
    api, payload, engine, _ = identity_api
    pair = register_and_login(api, payload)
    response = api.post(
        "/api/v1/devices",
        json={"label": "Device", "platform": "web", **extra},
        headers=authorization(pair),
    )
    assert response.status_code == 422
    with Session(engine) as session:
        assert session.scalar(select(func.count()).select_from(Device)) == 0


def test_device_creation_rechecks_lock_after_authentication(identity_api, monkeypatch):
    from app.modules.identity import devices

    api, payload, engine, _ = identity_api
    pair = register_and_login(api, payload)
    original = devices.register_device

    def locked_between_auth_and_mutation(session, user_id, data):
        with engine.begin() as connection:
            connection.execute(update(User).where(User.id == user_id).values(is_locked=True))
        return original(session, user_id, data)

    monkeypatch.setattr(devices, "register_device", locked_between_auth_and_mutation)
    response = api.post(
        "/api/v1/devices", json={"label": "Device", "platform": "web"}, headers=authorization(pair)
    )
    assert response.status_code == 401
    with Session(engine) as session:
        assert session.scalar(select(func.count()).select_from(Device)) == 0


def test_refresh_outbox_failure_does_not_consume_token(identity_api, monkeypatch):
    from app.modules.identity import sessions

    api, payload, _, _ = identity_api
    pair = register_and_login(api, payload)
    original = sessions.identity_event

    def fail_event(*args, **kwargs):
        raise RuntimeError("Synthetic event failure")

    monkeypatch.setattr(sessions, "identity_event", fail_event)
    assert refresh(api, pair).status_code == 500
    assert api.get("/api/v1/me", headers=authorization(pair)).status_code == 200
    monkeypatch.setattr(sessions, "identity_event", original)
    assert refresh(api, pair).status_code == 200


def test_refresh_redis_failure_does_not_consume_token(identity_api, monkeypatch):
    from redis.exceptions import ConnectionError as RedisConnectionError

    api, payload, _, _ = identity_api
    pair = register_and_login(api, payload)
    original = api.app.state.redis.eval

    def unavailable(*args, **kwargs):
        raise RedisConnectionError("Synthetic Redis failure")

    monkeypatch.setattr(api.app.state.redis, "eval", unavailable)
    assert refresh(api, pair).status_code == 503
    monkeypatch.setattr(api.app.state.redis, "eval", original)
    assert refresh(api, pair).status_code == 200
