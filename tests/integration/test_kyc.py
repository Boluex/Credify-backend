import io
import json
import logging
import os
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from threading import Barrier
from uuid import UUID, uuid4

import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
from pydantic import SecretStr
from redis.exceptions import ConnectionError as RedisConnectionError
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.logging import JsonFormatter
from app.database.models import OutboxEvent
from app.main import create_app
from app.modules.identity.administration import change_demo_admin_role
from app.modules.identity.models import AuthSession, SecurityAudit, User
from app.modules.kyc import review, service
from app.modules.kyc.crypto import KycCipher
from app.modules.kyc.maintenance import purge_expired, rotate_keys
from app.modules.kyc.models import KycAudit, KycSubmission
from app.modules.kyc.schemas import CONSENT_VERSION, SubmissionRequest

pytestmark = pytest.mark.integration


@pytest.fixture
def kyc_api(database):
    redis_url = os.environ.get("CREDIFY_TEST_REDIS_URL")
    if not redis_url:
        pytest.skip("Dedicated Redis is required for KYC API checks")
    engine, _ = database
    settings = Settings(
        _env_file=None,
        environment="test",
        database_url=engine.url.render_as_string(hide_password=False),
        redis_url=redis_url,
        auth_ip_attempts=1000,
        auth_contact_attempts=100,
        kyc_enabled=True,
        kyc_encryption_keys=[SecretStr(Fernet.generate_key().decode())],
        kyc_submission_attempts_per_hour=50,
    )
    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    handler.setFormatter(JsonFormatter())
    with TestClient(create_app(settings), client=(f"kyc-{uuid4().hex}", 5000)) as api:
        logging.getLogger("credify").handlers = [handler]
        yield api, engine, stream


def create_account(api, engine, *, admin=False):
    payload = {
        "full_name": "Synthetic Demo Customer",
        "contact": f"demo-{uuid4().hex}@example.com",
        "password": "synthetic customer passphrase",
    }
    response = api.post("/api/v1/auth/register", json=payload)
    assert response.status_code == 201
    user_id = response.json()["id"]
    if admin:
        with Session(engine, expire_on_commit=False) as session:
            change_demo_admin_role(session, UUID(user_id), grant=True)
    credentials = {key: payload[key] for key in ["contact", "password"]}
    response = api.post("/api/v1/auth/login", json=credentials)
    assert response.status_code == 200
    pair = response.json()
    return {
        "id": user_id,
        "headers": {"Authorization": "Bearer " + pair["access_token"]},
        "credentials": credentials,
        "pair": pair,
    }


def identity_payload(**overrides):
    return {
        "kind": "bvn",
        "identifier": "12345678901",
        "legal_name": "Synthetic Private Identity",
        "date_of_birth": "2000-01-02",
        "consent": True,
        "demo_data_only": True,
        "consent_version": CONSENT_VERSION,
        **overrides,
    }


def submit(api, owner, **overrides):
    return api.post(
        "/api/v1/kyc/submissions", json=identity_payload(**overrides), headers=owner["headers"]
    )


def claim(api, admin, row, revision=None):
    return api.post(
        f"/api/v1/admin/kyc/submissions/{row['id']}/start-review",
        json={"expected_revision": revision or row["revision"]},
        headers=admin["headers"],
    )


def sensitive(api, admin, row):
    return api.post(
        f"/api/v1/admin/kyc/submissions/{row['id']}/sensitive",
        json={"expected_revision": row["revision"]},
        headers=admin["headers"],
    )


def decide(api, admin, row, *, approved=True, revision=None):
    return api.post(
        f"/api/v1/admin/kyc/submissions/{row['id']}/review",
        json={
            "expected_revision": revision or row["revision"],
            "decision": "APPROVED_BY_ADMIN_FOR_DEMO" if approved else "REJECTED",
            "reason_code": "demo_review_completed" if approved else "incomplete_information",
        },
        headers=admin["headers"],
    )


def test_submission_is_encrypted_masked_self_declared_and_audited(kyc_api):
    api, engine, stream = kyc_api
    owner = create_account(api, engine)
    response = submit(api, owner)
    assert response.status_code == 201
    row = response.json()
    assert row["status"] == "SUBMITTED"
    assert row["officially_verified"] is False
    assert row["assessment_scope"] == "SELF_DECLARED_DEMO"
    assert row["masked_identifier"] == "*******8901"
    assert row["data_state"] == "AVAILABLE"
    assert row["revision"] == 1
    with Session(engine) as session:
        stored = session.get(KycSubmission, UUID(row["id"]))
        encrypted = stored.encrypted_payload
        assert stored.identifier_last4 == "8901"
        assert stored.expires_at - stored.consented_at == timedelta(days=7)
        audits = list(session.scalars(select(KycAudit)))
        assert [entry.action for entry in audits] == ["submitted"]
        events = json.dumps([entry.payload for entry in session.scalars(select(OutboxEvent))])
        customer = session.get(User, UUID(owner["id"]))
        assert customer.tier == 0 and not customer.contact_verified
    for secret in ["12345678901", "Synthetic Private Identity", "2000-01-02"]:
        assert secret.encode() not in encrypted
        assert secret not in response.text + events + stream.getvalue()


def test_collection_disabled_is_explicit_and_stores_nothing(identity_api):
    api, credentials, engine, _ = identity_api
    assert api.get("/api/v1/kyc/policy").json()["enabled"] is False
    api.post("/api/v1/auth/register", json=credentials)
    pair = api.post(
        "/api/v1/auth/login", json={key: credentials[key] for key in ["contact", "password"]}
    ).json()
    response = api.post(
        "/api/v1/kyc/submissions",
        json=identity_payload(),
        headers={"Authorization": "Bearer " + pair["access_token"]},
    )
    assert response.status_code == 503
    with Session(engine) as session:
        assert session.scalar(select(func.count()).select_from(KycSubmission)) == 0


def test_owner_cannot_read_or_withdraw_another_customer_submission(kyc_api):
    api, engine, _ = kyc_api
    alice, bob = create_account(api, engine), create_account(api, engine)
    row = submit(api, alice).json()
    assert (
        api.get(f"/api/v1/kyc/submissions/{row['id']}", headers=bob["headers"]).status_code == 404
    )
    assert api.get("/api/v1/kyc/submissions", headers=bob["headers"]).json() == []
    assert (
        api.post(
            f"/api/v1/kyc/submissions/{row['id']}/withdraw",
            json={"expected_revision": 1},
            headers=bob["headers"],
        ).status_code
        == 404
    )


def test_customer_and_anonymous_access_cannot_use_review_endpoints(kyc_api):
    api, engine, _ = kyc_api
    owner = create_account(api, engine)
    row = submit(api, owner).json()
    assert api.get("/api/v1/admin/kyc/submissions", headers=owner["headers"]).status_code == 403
    assert claim(api, owner, row).status_code == 403
    assert sensitive(api, owner, row).status_code == 403
    assert api.get("/api/v1/kyc/submissions").status_code == 401
    assert api.post("/api/v1/kyc/submissions", json=identity_payload()).status_code == 401


def test_duplicate_active_submission_conflicts_but_kinds_are_independent(kyc_api):
    api, engine, _ = kyc_api
    owner = create_account(api, engine)
    assert submit(api, owner).status_code == 201
    assert submit(api, owner).status_code == 409
    assert submit(api, owner, kind="nin", identifier="98765432109").status_code == 201
    with Session(engine) as session:
        assert session.scalar(select(func.count()).select_from(KycSubmission)) == 2


def test_full_demo_review_is_explicit_does_not_grant_tiers_and_requires_audited_access(kyc_api):
    api, engine, stream = kyc_api
    owner, admin = create_account(api, engine), create_account(api, engine, admin=True)
    row = submit(api, owner).json()
    queue = api.get("/api/v1/admin/kyc/submissions", headers=admin["headers"])
    assert queue.status_code == 200 and queue.json()[0]["id"] == row["id"]
    assert "Synthetic Private Identity" not in queue.text
    response = claim(api, admin, row)
    assert response.status_code == 200
    row = response.json()
    assert row["status"] == "UNDER_REVIEW" and row["revision"] == 2
    assert decide(api, admin, row).status_code == 409
    full = sensitive(api, admin, row)
    assert full.status_code == 200
    assert full.json()["identifier"] == "12345678901"
    assert full.json()["legal_name"] == "Synthetic Private Identity"
    assert full.headers["Cache-Control"] == "no-store"
    response = decide(api, admin, row)
    assert response.status_code == 200
    approved = response.json()
    assert approved["status"] == "APPROVED_BY_ADMIN_FOR_DEMO" and approved["revision"] == 3
    assert approved["officially_verified"] is False
    assert sensitive(api, admin, approved).status_code == 409
    with Session(engine) as session:
        customer = session.get(User, UUID(owner["id"]))
        assert customer.tier == 0 and not customer.contact_verified
        actions = [
            a.action for a in session.scalars(select(KycAudit).order_by(KycAudit.occurred_at))
        ]
        assert actions == ["submitted", "review_started", "sensitive_accessed", "review_decided"]
        event_payloads = json.dumps(
            [event.payload for event in session.scalars(select(OutboxEvent))]
        )
    for secret in ["12345678901", "Synthetic Private Identity", "2000-01-02"]:
        assert secret not in stream.getvalue() + event_payloads


def test_admin_cannot_review_their_own_submission(kyc_api):
    api, engine, _ = kyc_api
    admin = create_account(api, engine, admin=True)
    row = submit(api, admin).json()
    assert claim(api, admin, row).status_code == 403
    assert api.get("/api/v1/admin/kyc/submissions", headers=admin["headers"]).json() == []


def test_review_claim_is_exclusive_and_revision_checked(kyc_api):
    api, engine, _ = kyc_api
    owner = create_account(api, engine)
    first, second = create_account(api, engine, admin=True), create_account(api, engine, admin=True)
    original = submit(api, owner).json()
    row = claim(api, first, original).json()
    assert claim(api, second, original).status_code == 409
    assert claim(api, second, row).status_code == 409
    assert sensitive(api, second, row).status_code == 409
    assert decide(api, first, row, approved=False, revision=1).status_code == 409
    assert claim(api, first, row).json()["revision"] == 2


def test_rejection_allows_new_submission_with_a_new_history_record(kyc_api):
    api, engine, _ = kyc_api
    owner, admin = create_account(api, engine), create_account(api, engine, admin=True)
    first = submit(api, owner).json()
    row = claim(api, admin, first).json()
    assert decide(api, admin, row, approved=False).json()["status"] == "REJECTED"
    second = submit(api, owner)
    assert second.status_code == 201 and second.json()["id"] != first["id"]
    assert len(api.get("/api/v1/kyc/submissions", headers=owner["headers"]).json()) == 2


def test_withdrawal_erases_data_even_when_collection_and_keys_are_disabled(kyc_api):
    api, engine, _ = kyc_api
    owner = create_account(api, engine)
    row = submit(api, owner).json()
    api.app.state.settings.kyc_enabled = False
    api.app.state.kyc_cipher = None
    response = api.post(
        f"/api/v1/kyc/submissions/{row['id']}/withdraw",
        json={"expected_revision": 1},
        headers=owner["headers"],
    )
    assert response.status_code == 200
    assert response.json()["status"] == "WITHDRAWN"
    assert response.json()["masked_identifier"] is None
    with Session(engine) as session:
        stored = session.get(KycSubmission, UUID(row["id"]))
        assert stored.encrypted_payload is None and stored.identifier_last4 is None
        assert stored.purged_at is not None


def test_admin_requires_recent_password_login_even_after_refresh(kyc_api):
    api, engine, _ = kyc_api
    owner, admin = create_account(api, engine), create_account(api, engine, admin=True)
    row = submit(api, owner).json()
    with engine.begin() as connection:
        connection.execute(
            update(AuthSession)
            .where(AuthSession.id == UUID(admin["pair"]["session_id"]))
            .values(created_at=datetime.now(UTC) - timedelta(minutes=16))
        )
    pair = api.post(
        "/api/v1/auth/refresh", json={"refresh_token": admin["pair"]["refresh_token"]}
    ).json()
    admin["headers"] = {"Authorization": "Bearer " + pair["access_token"]}
    response = claim(api, admin, row)
    assert (
        response.status_code == 403 and response.json()["error"]["code"] == "fresh_login_required"
    )


def test_submission_rate_limit_uses_real_redis(kyc_api):
    api, engine, _ = kyc_api
    owner = create_account(api, engine)
    api.app.state.settings.kyc_submission_attempts_per_hour = 1
    assert submit(api, owner).status_code == 201
    assert submit(api, owner, kind="nin").status_code == 429
    assert 0 < api.app.state.redis.ttl(f"credify:kyc:submission:{owner['id']}") <= 3600


def test_redis_outage_stops_collection_without_storing_data(kyc_api, monkeypatch):
    api, engine, _ = kyc_api
    owner = create_account(api, engine)

    def unavailable(*args, **kwargs):
        raise RedisConnectionError("private error sentinel")

    monkeypatch.setattr(api.app.state.redis, "eval", unavailable)
    response = submit(api, owner)
    assert response.status_code == 503
    assert "private error sentinel" not in response.text
    with Session(engine) as session:
        assert session.scalar(select(func.count()).select_from(KycSubmission)) == 0


def test_submission_audit_failure_rolls_back_data_and_event(kyc_api, monkeypatch):
    api, engine, stream = kyc_api
    owner = create_account(api, engine)

    def fail(*args, **kwargs):
        raise RuntimeError("12345678901 Synthetic Private Identity")

    monkeypatch.setattr(service, "record_action", fail)
    response = submit(api, owner)
    assert response.status_code == 500
    assert "12345678901" not in response.text + stream.getvalue()
    with Session(engine) as session:
        assert session.scalar(select(func.count()).select_from(KycSubmission)) == 0
        assert session.scalar(select(func.count()).select_from(KycAudit)) == 0
        assert (
            list(
                session.scalars(
                    select(OutboxEvent).where(OutboxEvent.topic == "credify.kyc.events")
                )
            )
            == []
        )


def test_sensitive_data_is_not_released_when_access_audit_fails(kyc_api, monkeypatch):
    api, engine, stream = kyc_api
    owner, admin = create_account(api, engine), create_account(api, engine, admin=True)
    row = claim(api, admin, submit(api, owner).json()).json()

    def fail(*args, **kwargs):
        raise RuntimeError("Synthetic audit failure")

    monkeypatch.setattr(review, "record_action", fail)
    response = sensitive(api, admin, row)
    assert response.status_code == 500
    assert "12345678901" not in response.text + stream.getvalue()
    with Session(engine) as session:
        assert (
            list(session.scalars(select(KycAudit).where(KycAudit.action == "sensitive_accessed")))
            == []
        )


def test_role_change_between_auth_and_review_is_rechecked(kyc_api, monkeypatch):
    api, engine, _ = kyc_api
    owner, admin = create_account(api, engine), create_account(api, engine, admin=True)
    row = submit(api, owner).json()
    original = review.start_review

    def demoted(*args, **kwargs):
        with engine.begin() as connection:
            connection.execute(
                update(User).where(User.id == UUID(admin["id"])).values(role="customer")
            )
        return original(*args, **kwargs)

    monkeypatch.setattr(review, "start_review", demoted)
    assert claim(api, admin, row).status_code == 403
    with Session(engine) as session:
        assert session.get(KycSubmission, UUID(row["id"])).status == "SUBMITTED"


def test_revoked_session_between_auth_and_sensitive_read_is_rechecked(kyc_api, monkeypatch):
    api, engine, _ = kyc_api
    owner, admin = create_account(api, engine), create_account(api, engine, admin=True)
    row = claim(api, admin, submit(api, owner).json()).json()
    original = review.read_sensitive_data

    def revoked(*args, **kwargs):
        with engine.begin() as connection:
            connection.execute(
                update(AuthSession)
                .where(AuthSession.id == UUID(admin["pair"]["session_id"]))
                .values(revoked_at=datetime.now(UTC))
            )
        return original(*args, **kwargs)

    monkeypatch.setattr(review, "read_sensitive_data", revoked)
    response = sensitive(api, admin, row)
    assert response.status_code == 401 and "12345678901" not in response.text


def test_expired_data_is_hidden_before_purge_and_erased_by_maintenance(kyc_api):
    api, engine, _ = kyc_api
    owner, admin = create_account(api, engine), create_account(api, engine, admin=True)
    row = claim(api, admin, submit(api, owner).json()).json()
    with engine.begin() as connection:
        connection.execute(
            update(KycSubmission)
            .where(KycSubmission.id == UUID(row["id"]))
            .values(expires_at=datetime.now(UTC) - timedelta(seconds=1))
        )
    detail = api.get(f"/api/v1/kyc/submissions/{row['id']}", headers=owner["headers"]).json()
    assert detail["data_state"] == "EXPIRED" and detail["masked_identifier"] is None
    assert sensitive(api, admin, row).status_code == 410
    with Session(engine, expire_on_commit=False) as session:
        assert purge_expired(session, 100) == 1
        assert purge_expired(session, 100) == 0
    with Session(engine) as session:
        stored = session.get(KycSubmission, UUID(row["id"]))
        assert stored.status == "EXPIRED" and stored.encrypted_payload is None
        assert stored.identifier_last4 is None and stored.purged_at is not None
    assert submit(api, owner).status_code == 201


def test_expired_active_submission_is_purged_during_resubmission(kyc_api):
    api, engine, _ = kyc_api
    owner = create_account(api, engine)
    first = submit(api, owner).json()
    with engine.begin() as connection:
        connection.execute(
            update(KycSubmission)
            .where(KycSubmission.id == UUID(first["id"]))
            .values(expires_at=datetime.now(UTC) - timedelta(seconds=1))
        )
    second = submit(api, owner)
    assert second.status_code == 201 and second.json()["id"] != first["id"]
    with Session(engine) as session:
        assert session.get(KycSubmission, UUID(first["id"])).encrypted_payload is None


def test_wrong_key_or_swapped_ciphertext_fails_closed(kyc_api):
    api, engine, stream = kyc_api
    owner, admin = create_account(api, engine), create_account(api, engine, admin=True)
    first = submit(api, owner).json()
    second = submit(api, owner, kind="nin", identifier="98765432109").json()
    row = claim(api, admin, first).json()
    with engine.begin() as connection:
        other = connection.scalar(
            select(KycSubmission.encrypted_payload).where(KycSubmission.id == UUID(second["id"]))
        )
        connection.execute(
            update(KycSubmission)
            .where(KycSubmission.id == UUID(first["id"]))
            .values(encrypted_payload=other)
        )
    response = sensitive(api, admin, row)
    assert response.status_code == 503
    assert "98765432109" not in response.text + stream.getvalue()
    api.app.state.kyc_cipher = KycCipher([SecretStr(Fernet.generate_key().decode())])
    assert sensitive(api, admin, row).status_code == 503


def test_rotation_is_context_checked_idempotent_and_handles_expiring_earlier_rows(kyc_api):
    api, engine, _ = kyc_api
    owner = create_account(api, engine)
    assert submit(api, owner).status_code == 201
    assert submit(api, owner, kind="nin").status_code == 201
    old = api.app.state.settings.kyc_encryption_keys
    primary = SecretStr(Fernet.generate_key().decode())
    ring = KycCipher([primary, *old])
    with Session(engine, expire_on_commit=False) as session:
        scanned, changed, cursor = rotate_keys(session, ring, 1)
        assert (scanned, changed) == (1, 1)
    with engine.begin() as connection:
        connection.execute(
            update(KycSubmission)
            .where(KycSubmission.id == cursor)
            .values(expires_at=datetime.now(UTC) - timedelta(seconds=1))
        )
    with Session(engine, expire_on_commit=False) as session:
        scanned, changed, final_cursor = rotate_keys(session, ring, 1, cursor)
        assert (scanned, changed) == (1, 1)
        assert final_cursor != cursor
        assert rotate_keys(session, ring, 100)[1] == 0
    with Session(engine) as session:
        retained = session.get(KycSubmission, final_cursor)
        assert Fernet(primary.get_secret_value().encode()).decrypt(retained.encrypted_payload)
        assert (
            session.scalar(
                select(func.count()).select_from(KycAudit).where(KycAudit.action == "key_rotated")
            )
            == 2
        )


@pytest.mark.parametrize(
    "updates",
    [
        {"revision": 0},
        {"status": "OFFICIALLY_VERIFIED"},
        {"encrypted_payload": None, "identifier_last4": None, "purged_at": datetime.now(UTC)},
    ],
)
def test_database_enforces_kyc_states_and_protected_data_consistency(kyc_api, updates):
    api, engine, _ = kyc_api
    owner = create_account(api, engine)
    row = submit(api, owner).json()
    with pytest.raises(IntegrityError), engine.begin() as connection:
        connection.execute(
            update(KycSubmission).where(KycSubmission.id == UUID(row["id"])).values(**updates)
        )


def test_operator_role_changes_are_durable_audited_and_revoke_old_sessions(kyc_api):
    api, engine, _ = kyc_api
    owner = create_account(api, engine)
    with Session(engine, expire_on_commit=False) as session:
        assert change_demo_admin_role(session, UUID(owner["id"]), grant=True)
        assert not change_demo_admin_role(session, UUID(owner["id"]), grant=True)
    assert api.get("/api/v1/me", headers=owner["headers"]).status_code == 401
    admin_pair = api.post("/api/v1/auth/login", json=owner["credentials"]).json()
    assert admin_pair["user"]["role"] == "admin"
    with Session(engine, expire_on_commit=False) as session:
        assert change_demo_admin_role(session, UUID(owner["id"]), grant=False)
        actions = [
            entry.action
            for entry in session.scalars(select(SecurityAudit).order_by(SecurityAudit.occurred_at))
        ]
        assert actions == ["admin_role_granted", "admin_role_revoked"]
    assert (
        api.get(
            "/api/v1/me", headers={"Authorization": "Bearer " + admin_pair["access_token"]}
        ).status_code
        == 401
    )


def test_simultaneous_submissions_create_one_record_and_one_submission_audit(kyc_api):
    api, engine, _ = kyc_api
    owner = create_account(api, engine)
    barrier = Barrier(2)

    def execute():
        barrier.wait(timeout=5)
        return submit(api, owner).status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(execute), pool.submit(execute)]
        assert sorted(future.result(timeout=15) for future in futures) == [201, 409]
    with Session(engine) as session:
        assert session.scalar(select(func.count()).select_from(KycSubmission)) == 1
        assert session.scalar(select(func.count()).select_from(KycAudit)) == 1


def test_opposite_reviewer_customer_lock_sets_do_not_deadlock(kyc_api):
    api, engine, _ = kyc_api
    alice, bob = create_account(api, engine, admin=True), create_account(api, engine, admin=True)
    alice_row, bob_row = submit(api, alice).json(), submit(api, bob).json()
    barrier = Barrier(2)

    def execute(actor, target):
        barrier.wait(timeout=5)
        return claim(api, actor, target).status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(execute, alice, bob_row), pool.submit(execute, bob, alice_row)]
        assert [future.result(timeout=15) for future in futures] == [200, 200]


def test_review_decision_rolls_back_if_its_audit_cannot_be_written(kyc_api, monkeypatch):
    api, engine, _ = kyc_api
    owner, admin = create_account(api, engine), create_account(api, engine, admin=True)
    row = claim(api, admin, submit(api, owner).json()).json()
    assert sensitive(api, admin, row).status_code == 200
    original = review.record_action

    def fail(*args, **kwargs):
        raise RuntimeError("Synthetic decision audit failure")

    monkeypatch.setattr(review, "record_action", fail)
    assert decide(api, admin, row).status_code == 500
    with Session(engine) as session:
        stored = session.get(KycSubmission, UUID(row["id"]))
        assert stored.status == "UNDER_REVIEW" and stored.revision == 2
        assert stored.reviewed_at is None
    monkeypatch.setattr(review, "record_action", original)
    assert decide(api, admin, row).status_code == 200


def test_withdrawal_and_audit_are_atomic(kyc_api, monkeypatch):
    api, engine, _ = kyc_api
    owner = create_account(api, engine)
    row = submit(api, owner).json()
    original = service.record_action

    def fail(*args, **kwargs):
        raise RuntimeError("Synthetic withdrawal audit failure")

    monkeypatch.setattr(service, "record_action", fail)
    path = f"/api/v1/kyc/submissions/{row['id']}/withdraw"
    assert (
        api.post(path, json={"expected_revision": 1}, headers=owner["headers"]).status_code == 500
    )
    with Session(engine) as session:
        stored = session.get(KycSubmission, UUID(row["id"]))
        assert stored.encrypted_payload is not None and stored.purged_at is None
        assert stored.status == "SUBMITTED" and stored.revision == 1
    monkeypatch.setattr(service, "record_action", original)
    assert (
        api.post(path, json={"expected_revision": 1}, headers=owner["headers"]).status_code == 200
    )


def test_active_kind_uniqueness_is_enforced_by_postgres(kyc_api):
    api, engine, _ = kyc_api
    owner = create_account(api, engine)
    assert submit(api, owner).status_code == 201
    identifier = uuid4()
    with pytest.raises(IntegrityError), Session(engine) as session, session.begin():
        session.add(
            KycSubmission(
                id=identifier,
                user_id=UUID(owner["id"]),
                kind="bvn",
                status="SUBMITTED",
                revision=1,
                encrypted_payload=api.app.state.kyc_cipher.encrypt(
                    identifier, UUID(owner["id"]), SubmissionRequest(**identity_payload())
                ),
                identifier_last4="8901",
                consent_version=CONSENT_VERSION,
                consented_at=datetime.now(UTC),
                expires_at=datetime.now(UTC) + timedelta(days=7),
            )
        )
        session.flush()
