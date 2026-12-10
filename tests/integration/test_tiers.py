import json
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from threading import Barrier
from uuid import UUID, uuid4

import pytest
from cryptography.fernet import Fernet
from pydantic import SecretStr
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.errors import ApplicationError
from app.core.tier_policy import DemoTierPolicy, business_day
from app.database.models import OutboxEvent
from app.modules.identity.administration import change_demo_admin_role
from app.modules.identity.models import AuthSession, User
from app.modules.identity.service import authenticate
from app.modules.kyc.crypto import KycCipher
from app.modules.kyc.models import KycSubmission
from app.modules.kyc.schemas import CONSENT_VERSION
from app.modules.tiers import eligibility, reservations
from app.modules.tiers.models import LimitReservation, TierAssignmentAudit
from app.modules.tiers.service import get_tier_status

pytestmark = pytest.mark.integration


@pytest.fixture
def tier_api(identity_api, demo_policy):
    api, payload, engine, stream = identity_api
    api.app.state.settings.demo_tier_policy = demo_policy
    response = api.post("/api/v1/auth/register", json=payload)
    assert response.status_code == 201
    credentials = {key: payload[key] for key in ("contact", "password")}
    pair = api.post("/api/v1/auth/login", json=credentials).json()
    owner = UUID(pair["user"]["id"])
    headers = {"Authorization": "Bearer " + pair["access_token"]}
    return api, owner, headers, engine, stream, credentials, pair


def evidence(engine, owner, *, kind="bvn", status="APPROVED_BY_ADMIN_FOR_DEMO"):
    now = datetime.now(UTC)
    with Session(engine) as session, session.begin():
        row = KycSubmission(
            user_id=owner,
            kind=kind,
            status=status,
            encrypted_payload=Fernet(Fernet.generate_key()).encrypt(b"synthetic fixture"),
            identifier_last4="8901",
            consent_version=CONSENT_VERSION,
            consented_at=now,
            expires_at=now + timedelta(days=1),
        )
        session.add(row)
        session.flush()
        return row.id


def reserve(engine, owner, policy, amount="60.00", workflow=None):
    workflow = workflow or uuid4()
    with Session(engine) as session, session.begin():
        row = reservations.reserve_capacity(session, owner, workflow, amount, "NGN", policy)
        assert row.workflow_id == workflow
    return workflow


def test_tiers_are_derived_from_configured_current_evidence_and_audited(tier_api):
    api, owner, headers, engine, stream, _, _ = tier_api
    initial = api.get("/api/v1/me/limits", headers=headers)
    assert initial.status_code == 200 and initial.json()["tier"] == 0
    assert initial.json()["remaining_ngn"] == "0.00"
    bvn = evidence(engine, owner)
    first = api.get("/api/v1/me/limits", headers=headers).json()
    assert first["tier"] == 1 and first["daily_ngn"] == "100.00"
    assert first["officially_verified"] is False and first["transfers_available"] is False
    assert api.get("/api/v1/me", headers=headers).json()["tier"] == 1
    evidence(engine, owner, kind="nin")
    assert api.get("/api/v1/me/limits", headers=headers).json()["tier"] == 2
    with Session(engine) as session, session.begin():
        session.execute(update(User).where(User.id == owner).values(contact_verified=True))
    # This operator test fixture does not implement a contact-verification endpoint.
    assert api.get("/api/v1/me/limits", headers=headers).json()["tier"] == 3
    with Session(engine) as session, session.begin():
        session.execute(update(User).where(User.id == owner).values(contact_verified=False))
    assert api.get("/api/v1/me/limits", headers=headers).json()["tier"] == 2
    response = api.post(
        f"/api/v1/kyc/submissions/{bvn}/withdraw", json={"expected_revision": 1}, headers=headers
    )
    assert response.status_code == 200
    assert api.get("/api/v1/me/limits", headers=headers).json()["tier"] == 0
    with Session(engine) as session:
        audits = list(session.scalars(select(TierAssignmentAudit)))
        assert sorted((row.before_tier, row.after_tier) for row in audits) == [
            (0, 1),
            (1, 2),
            (2, 0),
            (2, 3),
            (3, 2),
        ]
        events = list(
            session.scalars(
                select(OutboxEvent).where(OutboxEvent.event_type == "account.demo_tier_changed")
            )
        )
        assert len(events) == len(audits)
        serialized = json.dumps([row.payload for row in events]) + stream.getvalue()
    assert "8901" not in serialized and "synthetic fixture" not in serialized


@pytest.mark.parametrize("status", ["SUBMITTED", "UNDER_REVIEW", "REJECTED"])
def test_pending_and_rejected_evidence_does_not_grant_a_tier(tier_api, status):
    api, owner, headers, engine, *_ = tier_api
    evidence(engine, owner, status=status)
    assert api.get("/api/v1/me/limits", headers=headers).json()["tier"] == 0


def test_expiry_downgrades_without_waiting_for_purge_or_trusting_stored_tier(tier_api):
    api, owner, headers, engine, _, credentials, pair = tier_api
    row_id = evidence(engine, owner)
    assert api.get("/api/v1/me", headers=headers).json()["tier"] == 1
    with Session(engine) as session, session.begin():
        session.execute(
            update(KycSubmission)
            .where(KycSubmission.id == row_id)
            .values(expires_at=datetime.now(UTC) - timedelta(seconds=1))
        )
        session.execute(update(User).where(User.id == owner).values(tier=3))
    assert api.get("/api/v1/me", headers=headers).json()["tier"] == 0
    fresh = api.post("/api/v1/auth/login", json=credentials)
    assert fresh.status_code == 200 and fresh.json()["user"]["tier"] == 0
    rotated = api.post("/api/v1/auth/refresh", json={"refresh_token": pair["refresh_token"]})
    assert rotated.status_code == 200 and rotated.json()["user"]["tier"] == 0


def test_disabled_policy_demotes_and_denies_new_capacity(tier_api):
    api, owner, headers, engine, *_ = tier_api
    evidence(engine, owner)
    assert api.get("/api/v1/me/limits", headers=headers).json()["tier"] == 1
    api.app.state.settings.demo_tier_policy = DemoTierPolicy()
    result = api.get("/api/v1/me/limits", headers=headers).json()
    assert result["tier"] == 0 and result["per_transfer_ngn"] is None
    with (
        pytest.raises(ApplicationError, match="disabled"),
        Session(engine) as session,
        session.begin(),
    ):
        reservations.reserve_capacity(session, owner, uuid4(), "1.00", "NGN", DemoTierPolicy())


def test_limits_endpoint_requires_auth_and_rechecks_revocation(tier_api, monkeypatch):
    api, owner, headers, engine, _, _, pair = tier_api
    assert api.get("/api/v1/me/limits").status_code == 401
    with Session(engine, expire_on_commit=False) as session:
        authenticated = authenticate(session, pair["access_token"])
        with Session(engine) as other, other.begin():
            other.execute(
                update(AuthSession)
                .where(AuthSession.id == UUID(pair["session_id"]))
                .values(revoked_at=datetime.now(UTC))
            )
        with pytest.raises(ApplicationError) as error:
            get_tier_status(session, authenticated, api.app.state.settings.demo_tier_policy)
        assert error.value.status_code == 401
    assert api.get("/api/v1/me/limits", headers=headers).status_code == 401


def test_no_tier_or_policy_mutation_endpoint_and_client_tier_is_rejected(tier_api):
    api, _, headers, _, _, credentials, _ = tier_api
    assert api.post("/api/v1/me/limits", json={"tier": 3}, headers=headers).status_code == 405
    assert api.post("/api/v1/auth/login", json={**credentials, "tier": 3}).status_code == 422


def test_exact_caps_and_released_capacity(tier_api, demo_policy):
    api, owner, headers, engine, *_ = tier_api
    evidence(engine, owner)
    first = reserve(engine, owner, demo_policy)
    second = reserve(engine, owner, demo_policy, "40.00")
    result = api.get("/api/v1/me/limits", headers=headers).json()
    assert result["used_ngn"] == "100.00" and result["remaining_ngn"] == "0.00"
    with pytest.raises(ApplicationError) as error:
        reserve(engine, owner, demo_policy, "0.01")
    assert error.value.code == "daily_limit_exceeded"
    with Session(engine) as session, session.begin():
        reservations.release_capacity(session, owner, second)
        reservations.release_capacity(session, owner, second)
    reserve(engine, owner, demo_policy, "40.00")
    with pytest.raises(ApplicationError) as error:
        reserve(engine, owner, demo_policy, "60.01")
    assert error.value.code == "transfer_limit_exceeded"
    with Session(engine) as session:
        assert session.get(LimitReservation, first).state == "RESERVED"


def test_duplicate_reservation_is_idempotent_and_changed_amount_conflicts(tier_api, demo_policy):
    _, owner, _, engine, *_ = tier_api
    evidence(engine, owner)
    workflow = reserve(engine, owner, demo_policy)
    reserve(engine, owner, demo_policy, "60", workflow)
    with pytest.raises(ApplicationError) as error:
        reserve(engine, owner, demo_policy, "59.99", workflow)
    assert error.value.code == "reservation_conflict"
    with Session(engine) as session:
        assert session.scalar(select(func.count()).select_from(LimitReservation)) == 1
        assert (
            session.scalar(
                select(func.count())
                .select_from(OutboxEvent)
                .where(OutboxEvent.event_type == "account.limit_reserved")
            )
            == 1
        )


@pytest.mark.parametrize(
    "amount,currency,code",
    [
        ("1.001", "NGN", "invalid_amount"),
        (1.00, "NGN", "invalid_amount"),
        ("1", "USD", "unsupported_currency"),
    ],
)
def test_internal_reservations_validate_exact_money(tier_api, demo_policy, amount, currency, code):
    _, owner, _, engine, *_ = tier_api
    evidence(engine, owner)
    with pytest.raises(ApplicationError) as error, Session(engine) as session, session.begin():
        reservations.reserve_capacity(session, owner, uuid4(), amount, currency, demo_policy)
    assert error.value.code == code


@pytest.mark.parametrize(
    "restriction", ["withdrawn", "expired", "locked", "inactive", "disabled", "lower_caps"]
)
def test_dispatch_rechecks_authorization_and_current_policy(
    tier_api, demo_policy, demo_policy_data, restriction
):
    _, owner, _, engine, *_ = tier_api
    row_id = evidence(engine, owner)
    workflow = reserve(engine, owner, demo_policy)
    with Session(engine) as session, session.begin():
        if restriction == "withdrawn":
            session.execute(
                update(KycSubmission)
                .where(KycSubmission.id == row_id)
                .values(
                    status="WITHDRAWN",
                    encrypted_payload=None,
                    identifier_last4=None,
                    purged_at=datetime.now(UTC),
                )
            )
        elif restriction == "expired":
            session.execute(
                update(KycSubmission)
                .where(KycSubmission.id == row_id)
                .values(expires_at=datetime.now(UTC) - timedelta(seconds=1))
            )
        elif restriction in ("locked", "inactive"):
            values = {"is_locked": True} if restriction == "locked" else {"is_active": False}
            session.execute(update(User).where(User.id == owner).values(**values))
    if restriction == "disabled":
        demo_policy = DemoTierPolicy()
    elif restriction == "lower_caps":
        demo_policy_data["rules"][0]["daily_ngn"] = "50"
        demo_policy_data["rules"][0]["per_transfer_ngn"] = "50"
        demo_policy = DemoTierPolicy.model_validate(demo_policy_data)
    with pytest.raises(ApplicationError), Session(engine) as session, session.begin():
        reservations.begin_dispatch(session, owner, workflow, demo_policy)
    with Session(engine) as session:
        assert session.get(LimitReservation, workflow).state == "RESERVED"


def test_unknown_capacity_never_expires_releases_or_dispatches_again(tier_api, demo_policy):
    _, owner, _, engine, *_ = tier_api
    evidence(engine, owner)
    workflow = reserve(engine, owner, demo_policy)
    with Session(engine) as session, session.begin():
        reservations.begin_dispatch(session, owner, workflow, demo_policy)
    with Session(engine) as session, session.begin():
        session.execute(
            update(LimitReservation)
            .where(LimitReservation.workflow_id == workflow)
            .values(reserved_on=business_day(datetime.now(UTC)) - timedelta(days=30))
        )
    reserve(engine, owner, demo_policy, "40.00")
    with pytest.raises(ApplicationError):
        reserve(engine, owner, demo_policy, "0.01")
    for action in (
        reservations.release_capacity,
        lambda s, u, w: reservations.begin_dispatch(s, u, w, demo_policy),
    ):
        with pytest.raises(ApplicationError), Session(engine) as session, session.begin():
            action(session, owner, workflow)
    with Session(engine) as session, session.begin():
        reservations.commit_capacity(session, owner, workflow)
        reservations.commit_capacity(session, owner, workflow)
    with Session(engine) as session:
        assert reservations.used_capacity(
            session, owner, business_day(datetime.now(UTC))
        ) == Decimal("100")
        assert session.get(LimitReservation, workflow).resolved_on == business_day(
            datetime.now(UTC)
        )


def test_committed_prior_day_does_not_consume_today_but_pending_does(tier_api, demo_policy):
    _, owner, _, engine, *_ = tier_api
    evidence(engine, owner)
    workflow = reserve(engine, owner, demo_policy)
    with Session(engine) as session, session.begin():
        reservations.begin_dispatch(session, owner, workflow, demo_policy)
        reservations.commit_capacity(session, owner, workflow)
    yesterday = business_day(datetime.now(UTC)) - timedelta(days=1)
    with Session(engine) as session, session.begin():
        session.execute(
            update(LimitReservation).values(reserved_on=yesterday, resolved_on=yesterday)
        )
    reserve(engine, owner, demo_policy)
    with Session(engine) as session, session.begin():
        session.execute(
            update(LimitReservation)
            .where(LimitReservation.state == "RESERVED")
            .values(reserved_on=yesterday)
        )
    with pytest.raises(ApplicationError):
        reserve(engine, owner, demo_policy, "40.01")


def test_reconciliation_remains_possible_after_account_lock_and_policy_disable(
    tier_api, demo_policy
):
    api, owner, headers, engine, *_ = tier_api
    evidence(engine, owner)
    workflow = reserve(engine, owner, demo_policy)
    with Session(engine) as session, session.begin():
        reservations.begin_dispatch(session, owner, workflow, demo_policy)
    with Session(engine) as session, session.begin():
        session.execute(update(User).where(User.id == owner).values(is_locked=True))
    api.app.state.settings.demo_tier_policy = DemoTierPolicy()
    with Session(engine) as session, session.begin():
        assert reservations.commit_capacity(session, owner, workflow).state == "COMMITTED"
    assert api.get("/api/v1/me/limits", headers=headers).status_code == 401


@pytest.mark.parametrize("same_workflow", [False, True])
def test_concurrent_reservations_cannot_oversubscribe_or_duplicate(
    tier_api, demo_policy, same_workflow
):
    _, owner, _, engine, *_ = tier_api
    evidence(engine, owner)
    barrier = Barrier(2)
    shared = uuid4()

    def attempt():
        barrier.wait(timeout=5)
        try:
            return reserve(engine, owner, demo_policy, workflow=shared if same_workflow else None)
        except ApplicationError as error:
            return error.code

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: attempt(), range(2)))
    if same_workflow:
        assert results == [shared, shared]
    else:
        assert results.count("daily_limit_exceeded") == 1
    with Session(engine) as session:
        assert session.scalar(select(func.count()).select_from(LimitReservation)) == 1
        assert reservations.used_capacity(
            session, owner, business_day(datetime.now(UTC))
        ) == Decimal("60")


def test_reservation_and_tier_audit_roll_back_if_event_write_fails(
    tier_api, demo_policy, monkeypatch
):
    _, owner, _, engine, *_ = tier_api
    evidence(engine, owner)

    def unavailable(*args):
        raise RuntimeError("synthetic event failure")

    monkeypatch.setattr(reservations, "reservation_event", unavailable)
    with pytest.raises(RuntimeError):
        reserve(engine, owner, demo_policy)
    with Session(engine) as session:
        assert session.scalar(select(func.count()).select_from(LimitReservation)) == 0
        assert session.scalar(select(func.count()).select_from(TierAssignmentAudit)) == 0
        assert session.get(User, owner).tier == 0


def test_tier_projection_and_outbox_are_atomic(tier_api, monkeypatch):
    api, owner, headers, engine, *_ = tier_api
    evidence(engine, owner)

    def unavailable(**kwargs):
        raise RuntimeError("synthetic audit failure")

    monkeypatch.setattr(eligibility, "TierAssignmentAudit", unavailable)
    assert api.get("/api/v1/me/limits", headers=headers).status_code == 500
    with Session(engine) as session:
        assert session.get(User, owner).tier == 0
        assert (
            session.scalar(
                select(func.count())
                .select_from(OutboxEvent)
                .where(OutboxEvent.event_type == "account.demo_tier_changed")
            )
            == 0
        )


@pytest.mark.parametrize(
    "values",
    [
        dict(amount=Decimal("-0.01")),
        dict(currency="USD"),
        dict(tier=0),
        dict(state="UNKNOWN", resolved_on=business_day(datetime.now(UTC))),
        dict(state="COMMITTED"),
    ],
)
def test_database_guards_reservation_shape(tier_api, demo_policy, values):
    _, owner, _, engine, *_ = tier_api
    with pytest.raises(IntegrityError), Session(engine) as session, session.begin():
        session.add(
            LimitReservation(
                **{
                    "workflow_id": uuid4(),
                    "user_id": owner,
                    "amount": Decimal("1.00"),
                    "currency": "NGN",
                    "tier": 1,
                    "policy_digest": demo_policy.digest,
                    "reserved_on": business_day(datetime.now(UTC)),
                    "state": "RESERVED",
                    **values,
                }
            )
        )
        session.flush()


@pytest.mark.parametrize("operation", ["login", "refresh"])
def test_tier_audit_failure_cannot_partially_issue_or_rotate_credentials(
    tier_api, monkeypatch, operation
):
    api, owner, _, engine, _, credentials, pair = tier_api
    evidence(engine, owner)
    with Session(engine) as session:
        before_count = session.scalar(select(func.count()).select_from(AuthSession))
        before_hash = session.get(AuthSession, UUID(pair["session_id"])).token_hash
    original = eligibility.TierAssignmentAudit

    def unavailable(**kwargs):
        raise RuntimeError("synthetic audit failure")

    monkeypatch.setattr(eligibility, "TierAssignmentAudit", unavailable)
    data = credentials if operation == "login" else {"refresh_token": pair["refresh_token"]}
    assert api.post("/api/v1/auth/" + operation, json=data).status_code == 500
    with Session(engine) as session:
        assert session.scalar(select(func.count()).select_from(AuthSession)) == before_count
        assert session.get(AuthSession, UUID(pair["session_id"])).token_hash == before_hash
        assert session.get(User, owner).tier == 0
    monkeypatch.setattr(eligibility, "TierAssignmentAudit", original)
    recovered = api.post("/api/v1/auth/" + operation, json=data)
    assert recovered.status_code == 200 and recovered.json()["user"]["tier"] == 1


def test_internal_primitive_requires_caller_transaction(tier_api, demo_policy):
    _, owner, _, engine, *_ = tier_api
    with pytest.raises(RuntimeError), Session(engine) as session:
        reservations.reserve_capacity(session, owner, uuid4(), "1", "NGN", demo_policy)


def test_loaded_user_is_refreshed_before_financial_eligibility(tier_api, demo_policy):
    _, owner, _, engine, *_ = tier_api
    evidence(engine, owner)
    with Session(engine, expire_on_commit=False) as session:
        with session.begin():
            loaded = session.get(User, owner)
            assert not loaded.is_locked
        with Session(engine) as other, other.begin():
            other.execute(update(User).where(User.id == owner).values(is_locked=True))
        with pytest.raises(ApplicationError) as error, session.begin():
            reservations.reserve_capacity(session, owner, uuid4(), "1", "NGN", demo_policy)
        assert error.value.code == "tier_ineligible"


@pytest.mark.parametrize("action", ["dispatch", "commit", "release"])
def test_state_transition_and_event_roll_back_together(tier_api, demo_policy, monkeypatch, action):
    _, owner, _, engine, *_ = tier_api
    evidence(engine, owner)
    workflow = reserve(engine, owner, demo_policy)
    before = "RESERVED"
    if action == "commit":
        with Session(engine) as session, session.begin():
            reservations.begin_dispatch(session, owner, workflow, demo_policy)
        before = "UNKNOWN"

    def unavailable(*args):
        raise RuntimeError("synthetic event failure")

    monkeypatch.setattr(reservations, "reservation_event", unavailable)
    with pytest.raises(RuntimeError), Session(engine) as session, session.begin():
        if action == "dispatch":
            reservations.begin_dispatch(session, owner, workflow, demo_policy)
        elif action == "commit":
            reservations.commit_capacity(session, owner, workflow)
        else:
            reservations.release_capacity(session, owner, workflow)
    with Session(engine) as session:
        assert session.get(LimitReservation, workflow).state == before
        assert reservations.used_capacity(
            session, owner, business_day(datetime.now(UTC))
        ) == Decimal("60")


def test_workflow_reservation_does_not_cross_owners_or_revive_terminal_states(
    tier_api, demo_policy
):
    _, owner, _, engine, *_ = tier_api
    evidence(engine, owner)
    workflow = reserve(engine, owner, demo_policy)
    with Session(engine) as session, session.begin():
        other = User(
            full_name="Synthetic Other Customer",
            contact=f"other-{uuid4().hex}@example.com",
            contact_kind="email",
            password_hash="unusable test fixture",
        )
        session.add(other)
        session.flush()
        other_id = other.id
    with pytest.raises(ApplicationError) as error:
        reserve(engine, other_id, demo_policy, workflow=workflow)
    assert error.value.code == "reservation_conflict"
    with pytest.raises(ApplicationError) as error, Session(engine) as session, session.begin():
        reservations.release_capacity(session, other_id, workflow)
    assert error.value.status_code == 404
    with Session(engine) as session, session.begin():
        reservations.release_capacity(session, owner, workflow)
    reserve(engine, owner, demo_policy, workflow=workflow)
    with pytest.raises(ApplicationError), Session(engine) as session, session.begin():
        reservations.begin_dispatch(session, owner, workflow, demo_policy)
    with pytest.raises(ApplicationError), Session(engine) as session, session.begin():
        reservations.commit_capacity(session, owner, workflow)


def test_capacity_aggregates_across_policy_versions_and_tier_downgrades(tier_api, demo_policy):
    api, owner, headers, engine, *_ = tier_api
    evidence(engine, owner)
    nin = evidence(engine, owner, kind="nin")
    reserve(engine, owner, demo_policy, "100.00")
    replacement = DemoTierPolicy.model_validate({**demo_policy.model_dump(), "version": "test-v2"})
    with pytest.raises(ApplicationError) as error:
        reserve(engine, owner, replacement, "100.01")
    assert error.value.code == "transfer_limit_exceeded"
    reserve(engine, owner, replacement, "1.00")
    with Session(engine) as session, session.begin():
        session.execute(
            update(KycSubmission)
            .where(KycSubmission.id == nin)
            .values(expires_at=datetime.now(UTC) - timedelta(seconds=1))
        )
    result = api.get("/api/v1/me/limits", headers=headers).json()
    assert (
        result["tier"] == 1 and result["used_ngn"] == "101.00" and result["remaining_ngn"] == "0.00"
    )
    with pytest.raises(ApplicationError) as error:
        reserve(engine, owner, replacement, "0.01")
    assert error.value.code == "daily_limit_exceeded"


def test_full_demo_review_grants_configured_tier_without_contact_verification(tier_api):
    api, owner, headers, engine, _, _, _ = tier_api
    settings = api.app.state.settings
    settings.kyc_enabled = True
    settings.kyc_encryption_keys = [SecretStr(Fernet.generate_key().decode())]
    api.app.state.kyc_cipher = KycCipher(settings.kyc_encryption_keys)
    payload = {
        "full_name": "Synthetic Demo Reviewer",
        "contact": f"reviewer-{uuid4().hex}@example.com",
        "password": "synthetic reviewer passphrase",
    }
    reviewer = api.post("/api/v1/auth/register", json=payload).json()
    with Session(engine) as session:
        change_demo_admin_role(session, UUID(reviewer["id"]), grant=True)
    pair = api.post(
        "/api/v1/auth/login", json={k: payload[k] for k in ("contact", "password")}
    ).json()
    admin_headers = {"Authorization": "Bearer " + pair["access_token"]}
    submitted = api.post(
        "/api/v1/kyc/submissions",
        headers=headers,
        json={
            "kind": "bvn",
            "identifier": "12345678901",
            "legal_name": "Synthetic Demo Customer",
            "date_of_birth": "2000-01-02",
            "consent": True,
            "demo_data_only": True,
            "consent_version": CONSENT_VERSION,
        },
    )
    assert submitted.status_code == 201
    path = "/api/v1/admin/kyc/submissions/" + submitted.json()["id"]
    assert (
        api.post(
            path + "/start-review", headers=admin_headers, json={"expected_revision": 1}
        ).status_code
        == 200
    )
    assert (
        api.post(
            path + "/sensitive", headers=admin_headers, json={"expected_revision": 2}
        ).status_code
        == 200
    )
    approved = api.post(
        path + "/review",
        headers=admin_headers,
        json={
            "expected_revision": 2,
            "decision": "APPROVED_BY_ADMIN_FOR_DEMO",
            "reason_code": "demo_review_completed",
        },
    )
    assert approved.status_code == 200
    result = api.get("/api/v1/me/limits", headers=headers).json()
    assert result["tier"] == 1 and result["officially_verified"] is False
    assert api.get("/api/v1/me", headers=headers).json()["contact_verified"] is False
