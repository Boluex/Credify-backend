from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from threading import Barrier
from uuid import uuid4

import pytest
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.database.models import OutboxEvent
from app.modules.accounts.models import CoreAccountMapping, CoreCustomerMapping, CoreOnboarding
from app.modules.beneficiaries.models import Beneficiary
from app.modules.identity.models import User
from app.modules.kyc.models import KycSubmission
from app.modules.kyc.schemas import CONSENT_VERSION

pytestmark = pytest.mark.integration


def create_user(api, *, name=None):
    label = uuid4().hex
    payload = {
        "full_name": name or f"Synthetic User {label[:8]}",
        "contact": f"beneficiary-{label}@example.com",
        "password": "a strong synthetic passphrase",
    }
    response = api.post("/api/v1/auth/register", json=payload)
    assert response.status_code == 201
    user_id = response.json()["id"]
    login = api.post(
        "/api/v1/auth/login",
        json={"contact": payload["contact"], "password": payload["password"]},
    )
    assert login.status_code == 200
    return user_id, {"Authorization": f"Bearer {login.json()['access_token']}"}, payload


def provision_recipient(
    engine,
    user_id,
    *,
    eligible=True,
    ready=True,
    with_account=True,
    active=True,
    locked=False,
):
    now = datetime.now(UTC)
    core_client_id = 5100 + int(uuid4().int % 800_000)
    with Session(engine) as session, session.begin():
        user = session.get(User, user_id)
        assert user is not None
        user.is_active = active
        user.is_locked = locked
        if eligible:
            session.add(
                KycSubmission(
                    user_id=user.id,
                    kind="bvn",
                    status="APPROVED_BY_ADMIN_FOR_DEMO",
                    encrypted_payload=b"synthetic test evidence",
                    identifier_last4="8901",
                    consent_version=CONSENT_VERSION,
                    consented_at=now,
                    expires_at=now + timedelta(days=1),
                )
            )
        if with_account:
            session.add(
                CoreCustomerMapping(
                    user_id=user.id,
                    tenant="synthetic-tenant",
                    core_client_id=core_client_id,
                    external_id=uuid4(),
                    office_id=7,
                )
            )
            session.flush()
            session.add(
                CoreAccountMapping(
                    user_id=user.id,
                    tenant="synthetic-tenant",
                    core_client_id=core_client_id,
                    core_account_id=core_client_id + 2_000_000,
                    external_id=uuid4(),
                    product_id=12,
                    purpose="primary_wallet",
                    currency="NGN",
                )
            )
            if ready:
                session.add(
                    CoreOnboarding(
                        user_id=user.id,
                        tenant="synthetic-tenant",
                        office_id=7,
                        product_id=12,
                        submitted_on=now.date(),
                        state="READY",
                    )
                )
            else:
                session.add(
                    CoreOnboarding(
                        user_id=user.id,
                        tenant="synthetic-tenant",
                        office_id=7,
                        product_id=12,
                        submitted_on=now.date(),
                        state="ACCOUNT_PENDING_APPROVAL",
                    )
                )


def enable_test_policy(api, demo_policy):
    api.app.state.settings.demo_tier_policy = demo_policy


def test_exact_recipient_add_list_duplicate_and_privacy(identity_api, demo_policy):
    api, _, engine, _ = identity_api
    enable_test_policy(api, demo_policy)
    owner_id, headers, _ = create_user(api)
    recipient_id, _, _ = create_user(api)
    provision_recipient(engine, owner_id)
    provision_recipient(engine, recipient_id)

    created = api.post(
        "/api/v1/beneficiaries",
        headers=headers,
        json={"recipient_user_id": recipient_id},
    )
    assert created.status_code == 201
    body = created.json()
    assert body["recipient_user_id"] == recipient_id
    assert set(body) == {"id", "recipient_user_id", "created_at"}
    assert "contact" not in created.text and "Synthetic User" not in created.text

    duplicate = api.post(
        "/api/v1/beneficiaries",
        headers=headers,
        json={"recipient_user_id": recipient_id},
    )
    assert duplicate.status_code == 200
    assert duplicate.json()["id"] == body["id"]
    assert api.get("/api/v1/beneficiaries", headers=headers).json() == [body]
    with Session(engine) as session:
        assert (
            session.scalar(
                select(func.count())
                .select_from(OutboxEvent)
                .where(OutboxEvent.event_type == "account.beneficiary_added")
            )
            == 1
        )
        event = session.scalar(
            select(OutboxEvent).where(OutboxEvent.event_type == "account.beneficiary_added")
        )
        assert recipient_id not in str(event.payload)
        assert "beneficiary-" not in str(event.payload)

    rejected = api.post(
        "/api/v1/beneficiaries",
        headers=headers,
        json={"recipient_user_id": recipient_id, "contact": "private@example.test"},
    )
    assert rejected.status_code == 422


def test_concurrent_duplicate_adds_create_one_owner_reference(identity_api, demo_policy):
    api, _, engine, _ = identity_api
    enable_test_policy(api, demo_policy)
    owner_id, headers, _ = create_user(api)
    recipient_id, _, _ = create_user(api)
    provision_recipient(engine, owner_id)
    provision_recipient(engine, recipient_id)
    barrier = Barrier(2)

    def add():
        barrier.wait(timeout=5)
        return api.post(
            "/api/v1/beneficiaries",
            headers=headers,
            json={"recipient_user_id": recipient_id},
        )

    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = list(pool.map(lambda _: add(), range(2)))
    assert sorted(response.status_code for response in responses) == [200, 201]
    assert responses[0].json()["id"] == responses[1].json()["id"]
    with Session(engine) as session:
        assert (
            session.scalar(
                select(func.count())
                .select_from(Beneficiary)
                .where(Beneficiary.owner_user_id == owner_id)
            )
            == 1
        )


def test_self_missing_ineligible_unmapped_and_unready_recipients_are_indistinguishable(
    identity_api, demo_policy
):
    api, _, engine, _ = identity_api
    enable_test_policy(api, demo_policy)
    owner_id, headers, _ = create_user(api)
    provision_recipient(engine, owner_id)
    candidate_ids = [owner_id, str(uuid4())]
    for flags in (
        {"eligible": False},
        {"with_account": False},
        {"ready": False},
        {"locked": True},
        {"active": False},
    ):
        candidate_id, _, _ = create_user(api)
        provision_recipient(engine, candidate_id, **flags)
        candidate_ids.append(candidate_id)

    outcomes = []
    for recipient_id in candidate_ids:
        response = api.post(
            "/api/v1/beneficiaries",
            headers=headers,
            json={"recipient_user_id": recipient_id},
        )
        outcomes.append((response.status_code, response.json()["error"]["code"]))
        assert response.json()["error"]["message"] == "This recipient is unavailable."
    assert set(outcomes) == {(404, "beneficiary_unavailable")}


def test_list_and_delete_are_owner_scoped(identity_api, demo_policy):
    api, _, engine, _ = identity_api
    enable_test_policy(api, demo_policy)
    owner_id, owner_headers, _ = create_user(api)
    recipient_id, _, _ = create_user(api)
    other_id, other_headers, _ = create_user(api)
    for user_id in (owner_id, recipient_id, other_id):
        provision_recipient(engine, user_id)
    created = api.post(
        "/api/v1/beneficiaries",
        headers=owner_headers,
        json={"recipient_user_id": recipient_id},
    )
    beneficiary_id = created.json()["id"]

    assert api.get("/api/v1/beneficiaries", headers=other_headers).json() == []
    denied = api.delete(f"/api/v1/beneficiaries/{beneficiary_id}", headers=other_headers)
    assert denied.status_code == 404
    assert denied.json()["error"]["code"] == "beneficiary_not_found"
    assert api.get("/api/v1/beneficiaries", headers=owner_headers).json() == [created.json()]

    removed = api.delete(f"/api/v1/beneficiaries/{beneficiary_id}", headers=owner_headers)
    assert removed.status_code == 204
    assert api.get("/api/v1/beneficiaries", headers=owner_headers).json() == []


def test_local_disabled_policy_rejects_beneficiary_creation(identity_api):
    api, _, engine, _ = identity_api
    owner_id, headers, _ = create_user(api)
    recipient_id, _, _ = create_user(api)
    provision_recipient(engine, owner_id)
    provision_recipient(engine, recipient_id)
    response = api.post(
        "/api/v1/beneficiaries",
        headers=headers,
        json={"recipient_user_id": recipient_id},
    )
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "beneficiaries_unavailable"


def test_database_constraints_reject_self_and_duplicate_beneficiaries(identity_api):
    api, _, engine, _ = identity_api
    owner_id, _, _ = create_user(api)
    recipient_id, _, _ = create_user(api)
    with pytest.raises(IntegrityError):
        with Session(engine) as session, session.begin():
            session.add(Beneficiary(owner_user_id=owner_id, recipient_user_id=owner_id))

    with Session(engine) as session, session.begin():
        session.add(Beneficiary(owner_user_id=owner_id, recipient_user_id=recipient_id))

    with pytest.raises(IntegrityError):
        with Session(engine) as session, session.begin():
            session.add(Beneficiary(owner_user_id=owner_id, recipient_user_id=recipient_id))
