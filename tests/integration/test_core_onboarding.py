from datetime import UTC, date, datetime, timedelta
from types import SimpleNamespace
from uuid import uuid4

import pytest
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.errors import ApplicationError
from app.database.models import OutboxEvent
from app.integrations.fineract.errors import CoreNotFound, CoreOutcomeUnknown, CoreRejected
from app.modules.accounts import onboarding
from app.modules.accounts.models import CoreAccountMapping, CoreCustomerMapping, CoreOnboarding
from app.modules.identity.models import User
from app.modules.kyc.models import KycSubmission
from app.modules.kyc.schemas import CONSENT_VERSION

pytestmark = pytest.mark.integration


class FakeCoreAdapter:
    """In-memory Fineract stand-in; all records and IDs are synthetic."""

    def __init__(self):
        self.client_creates = 0
        self.account_creates = 0
        self.clients = {}
        self.accounts = {}
        self.client_create_error = None
        self.account_create_error = None
        self.approval_error = None
        self.activation_error = None

    def create_client(self, *, external_id, office_id, **_kwargs):
        self.client_creates += 1
        if self.client_create_error:
            raise self.client_create_error
        client_id = 4100 + self.client_creates
        self.clients[client_id] = {
            "id": client_id,
            "externalId": str(external_id),
            "officeId": office_id,
            "active": True,
        }
        return client_id

    def get_client(self, client_id):
        return self.clients[client_id]

    def get_client_by_external_id(self, external_id):
        for client in self.clients.values():
            if client["externalId"] == str(external_id):
                return client
        raise CoreNotFound()

    def create_savings_account(self, *, external_id, client_id, product_id, **_kwargs):
        self.account_creates += 1
        if self.account_create_error:
            raise self.account_create_error
        account_id = 8200 + self.account_creates
        self.accounts[account_id] = SimpleNamespace(
            id=account_id,
            client_id=client_id,
            product_id=product_id,
            external_id=str(external_id),
            status=SimpleNamespace(active=False),
        )
        return account_id

    def get_account_by_external_id(self, external_id):
        for account in self.accounts.values():
            if account.external_id == str(external_id):
                return account
        raise CoreNotFound()

    def get_account(self, account_id):
        return self.accounts[account_id]

    def approve_account(self, account_id, *_args):
        assert account_id in self.accounts
        if self.approval_error:
            raise self.approval_error

    def activate_account(self, account_id, *_args):
        if self.activation_error:
            raise self.activation_error
        self.accounts[account_id].status.active = True


@pytest.fixture
def onboarding_user(identity_api):
    api, payload, engine, _ = identity_api
    response = api.post("/api/v1/auth/register", json=payload)
    assert response.status_code == 201
    with Session(engine) as session:
        user = session.scalar(select(User).where(User.contact == payload["contact"]))
        assert user is not None
        return user.id, engine


def add_approved_bvn(engine, user_id):
    now = datetime.now(UTC)
    with Session(engine) as session, session.begin():
        session.add(
            KycSubmission(
                user_id=user_id,
                kind="bvn",
                status="APPROVED_BY_ADMIN_FOR_DEMO",
                encrypted_payload=b"synthetic test evidence",
                identifier_last4="8901",
                consent_version=CONSENT_VERSION,
                consented_at=now,
                expires_at=now + timedelta(days=1),
            )
        )


def begin(engine, user_id, policy):
    with Session(engine, expire_on_commit=False) as session:
        return onboarding.begin_onboarding(
            session,
            user_id,
            policy=policy,
            tenant="synthetic-tenant",
            office_id=7,
            product_id=12,
            submitted_on=date(2026, 12, 7),
        )


def advance(engine, user_id, adapter, policy):
    with Session(engine, expire_on_commit=False) as session:
        return onboarding.advance_onboarding(
            session,
            user_id,
            adapter=adapter,
            policy=policy,
            first_name="Synthetic",
            last_name="Learner",
        )


def recover(engine, user_id, adapter, policy):
    with Session(engine, expire_on_commit=False) as session:
        return onboarding.recover_onboarding(session, user_id, adapter=adapter, policy=policy)


def test_onboarding_requires_current_eligibility_and_writes_nothing(onboarding_user, demo_policy):
    user_id, engine = onboarding_user
    with Session(engine) as session, pytest.raises(ApplicationError) as error:
        onboarding.begin_onboarding(
            session,
            user_id,
            policy=demo_policy,
            tenant="synthetic-tenant",
            office_id=7,
            product_id=12,
            submitted_on=date(2026, 12, 7),
        )
    assert error.value.code == "tier_ineligible"
    with Session(engine) as session:
        assert session.get(CoreOnboarding, user_id) is None
        assert (
            session.scalar(
                select(func.count())
                .select_from(OutboxEvent)
                .where(
                    OutboxEvent.event_type == "account.core_onboarding_changed",
                    OutboxEvent.aggregate_id == user_id,
                )
            )
            == 0
        )


def test_duplicate_intent_is_immutable(onboarding_user, demo_policy):
    user_id, engine = onboarding_user
    add_approved_bvn(engine, user_id)
    original = begin(engine, user_id, demo_policy)
    duplicate = begin(engine, user_id, demo_policy)
    assert duplicate.client_external_id == original.client_external_id
    assert duplicate.account_external_id == original.account_external_id
    assert duplicate.client_operation_key == original.client_operation_key
    with Session(engine) as session, pytest.raises(ApplicationError) as error:
        onboarding.begin_onboarding(
            session,
            user_id,
            policy=demo_policy,
            tenant="synthetic-tenant",
            office_id=7,
            product_id=99,
            submitted_on=date(2026, 12, 8),
        )
    assert error.value.code == "onboarding_configuration_conflict"


def test_unknown_client_create_recovers_by_exact_external_id(onboarding_user, demo_policy):
    user_id, engine = onboarding_user
    add_approved_bvn(engine, user_id)
    begin(engine, user_id, demo_policy)
    fake = FakeCoreAdapter()
    fake.client_create_error = CoreOutcomeUnknown()
    assert advance(engine, user_id, fake, demo_policy).state == "CLIENT_UNKNOWN"
    with Session(engine) as session:
        row = session.get(CoreOnboarding, user_id)
        fake.client_create_error = None
        fake.clients[4999] = {
            "id": 4999,
            "externalId": str(row.client_external_id),
            "officeId": row.office_id,
            "active": True,
        }
    assert recover(engine, user_id, fake, demo_policy).state == "CLIENT_MAPPED"
    assert fake.client_creates == 1
    with Session(engine) as session:
        mapping = session.get(CoreCustomerMapping, user_id)
        assert mapping.core_client_id == 4999
        row = session.get(CoreOnboarding, user_id)
        assert row.state == "CLIENT_MAPPED"


def test_unknown_create_not_found_requires_manual_review_without_retry(
    onboarding_user, demo_policy
):
    user_id, engine = onboarding_user
    add_approved_bvn(engine, user_id)
    begin(engine, user_id, demo_policy)
    fake = FakeCoreAdapter()
    fake.client_create_error = CoreOutcomeUnknown()
    assert advance(engine, user_id, fake, demo_policy).state == "CLIENT_UNKNOWN"
    fake.client_create_error = None
    reviewed = recover(engine, user_id, fake, demo_policy)
    assert reviewed.state == "MANUAL_REVIEW"
    assert reviewed.last_error_code == "unknown_create_not_found"
    assert advance(engine, user_id, fake, demo_policy).state == "MANUAL_REVIEW"
    assert fake.client_creates == 1


def test_full_synthetic_lifecycle_maps_client_and_primary_account(onboarding_user, demo_policy):
    user_id, engine = onboarding_user
    add_approved_bvn(engine, user_id)
    begin(engine, user_id, demo_policy)
    fake = FakeCoreAdapter()
    expected_states = ["CLIENT_MAPPED", "ACCOUNT_PENDING_APPROVAL", "ACCOUNT_ACTIVATING", "READY"]
    for expected in expected_states:
        assert advance(engine, user_id, fake, demo_policy).state == expected
    with Session(engine) as session:
        customer = session.get(CoreCustomerMapping, user_id)
        account = session.scalar(
            select(CoreAccountMapping).where(CoreAccountMapping.user_id == user_id)
        )
        assert customer.core_client_id == account.core_client_id
        assert (account.core_account_id, account.product_id, account.currency) == (8201, 12, "NGN")
        events = list(session.scalars(select(OutboxEvent)))
        onboarding_events = [
            event for event in events if event.event_type == "account.core_onboarding_changed"
        ]
        assert len(onboarding_events) >= len(expected_states)
        assert all("Synthetic" not in str(event.payload) for event in onboarding_events)


@pytest.mark.parametrize("rejected_stage", ["approval", "activation"])
def test_definite_lifecycle_rejection_requires_manual_review(
    onboarding_user, demo_policy, rejected_stage
):
    user_id, engine = onboarding_user
    add_approved_bvn(engine, user_id)
    begin(engine, user_id, demo_policy)
    fake = FakeCoreAdapter()
    assert advance(engine, user_id, fake, demo_policy).state == "CLIENT_MAPPED"
    assert advance(engine, user_id, fake, demo_policy).state == "ACCOUNT_PENDING_APPROVAL"
    if rejected_stage == "activation":
        assert advance(engine, user_id, fake, demo_policy).state == "ACCOUNT_ACTIVATING"
        fake.activation_error = CoreRejected()
    else:
        fake.approval_error = CoreRejected()

    result = advance(engine, user_id, fake, demo_policy)
    assert result.state == "MANUAL_REVIEW"
    assert result.last_error_code == "core_command_rejected"
    assert all(not account.status.active for account in fake.accounts.values())


def test_composite_foreign_key_rejects_another_users_client(onboarding_user, demo_policy):
    first_user_id, engine = onboarding_user
    add_approved_bvn(engine, first_user_id)
    begin(engine, first_user_id, demo_policy)
    fake = FakeCoreAdapter()
    assert advance(engine, first_user_id, fake, demo_policy).state == "CLIENT_MAPPED"
    with Session(engine) as session, session.begin():
        first = session.get(CoreCustomerMapping, first_user_id)
        second_user = User(
            full_name="Synthetic Second Learner",
            contact=f"second-{uuid4().hex}@example.com",
            contact_kind="email",
            password_hash="synthetic-not-a-real-password-hash",
        )
        session.add(second_user)
        session.flush()
        other_id = second_user.id
        session.add(
            CoreAccountMapping(
                user_id=other_id,
                tenant=first.tenant,
                core_client_id=first.core_client_id,
                core_account_id=9901,
                external_id=uuid4(),
                product_id=12,
            )
        )
        with pytest.raises(IntegrityError):
            session.flush()
        session.rollback()


def test_onboarding_row_and_outbox_event_commit_atomically(
    onboarding_user, demo_policy, monkeypatch
):
    user_id, engine = onboarding_user
    add_approved_bvn(engine, user_id)

    def fail_event(*_args, **_kwargs):
        raise RuntimeError("synthetic outbox failure")

    monkeypatch.setattr(onboarding, "_event", fail_event)
    with Session(engine) as session, pytest.raises(RuntimeError, match="synthetic outbox failure"):
        onboarding.begin_onboarding(
            session,
            user_id,
            policy=demo_policy,
            tenant="synthetic-tenant",
            office_id=7,
            product_id=12,
            submitted_on=date(2026, 12, 7),
        )
    with Session(engine) as session:
        assert session.get(CoreOnboarding, user_id) is None
        assert (
            session.scalar(
                select(func.count())
                .select_from(OutboxEvent)
                .where(
                    OutboxEvent.event_type == "account.core_onboarding_changed",
                    OutboxEvent.aggregate_id == user_id,
                )
            )
            == 0
        )
