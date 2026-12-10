from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from threading import Barrier
from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.database.models import OutboxEvent
from app.integrations.fineract.adapter import TransferReceipt
from app.integrations.fineract.errors import CoreOutcomeUnknown, CoreRejected, CoreUnavailable
from app.modules.accounts.dependencies import get_core_adapter, get_transfer_core_adapter
from app.modules.accounts.models import CoreAccountMapping, CoreCustomerMapping, CoreOnboarding
from app.modules.kyc.models import KycSubmission
from app.modules.kyc.schemas import CONSENT_VERSION
from app.modules.tiers.models import LimitReservation
from app.modules.transfers.models import TransferWorkflow
from app.modules.transfers.operations import list_unknown_transfer_cases

pytestmark = pytest.mark.integration


def create_user(api):
    payload = {
        "full_name": f"Synthetic Transfer {uuid4().hex[:8]}",
        "contact": f"transfer-{uuid4().hex}@example.com",
        "password": "a strong synthetic passphrase",
    }
    registered = api.post("/api/v1/auth/register", json=payload)
    assert registered.status_code == 201
    user_id = UUID(registered.json()["id"])
    logged_in = api.post(
        "/api/v1/auth/login",
        json={"contact": payload["contact"], "password": payload["password"]},
    )
    assert logged_in.status_code == 200
    return user_id, {"Authorization": f"Bearer {logged_in.json()['access_token']}"}


def provision_ready_user(engine, user_id):
    now = datetime.now(UTC)
    core_client_id = 1_000_000 + uuid4().int % 800_000_000
    with Session(engine) as session, session.begin():
        session.add(
            KycSubmission(
                user_id=user_id,
                kind="bvn",
                status="APPROVED_BY_ADMIN_FOR_DEMO",
                encrypted_payload=b"synthetic transfer fixture",
                identifier_last4="6712",
                consent_version=CONSENT_VERSION,
                consented_at=now,
                expires_at=now + timedelta(days=1),
            )
        )
        session.add(
            CoreCustomerMapping(
                user_id=user_id,
                tenant="synthetic-tenant",
                core_client_id=core_client_id,
                external_id=uuid4(),
                office_id=7,
            )
        )
        session.flush()
        session.add(
            CoreAccountMapping(
                user_id=user_id,
                tenant="synthetic-tenant",
                core_client_id=core_client_id,
                core_account_id=core_client_id + 900_000_000,
                external_id=uuid4(),
                product_id=12,
                purpose="primary_wallet",
                currency="NGN",
            )
        )
        session.add(
            CoreOnboarding(
                user_id=user_id,
                tenant="synthetic-tenant",
                office_id=7,
                product_id=12,
                submitted_on=now.date(),
                state="READY",
            )
        )


def setup_sender_and_recipients(api, engine, demo_policy, recipient_count=1):
    api.app.state.settings.demo_tier_policy = demo_policy
    owner_id, owner_headers = create_user(api)
    provision_ready_user(engine, owner_id)
    recipients = []
    for _ in range(recipient_count):
        recipient_id, _ = create_user(api)
        provision_ready_user(engine, recipient_id)
        response = api.post(
            "/api/v1/beneficiaries",
            headers=owner_headers,
            json={"recipient_user_id": str(recipient_id)},
        )
        assert response.status_code == 201
        recipients.append((recipient_id, response.json()["id"]))
    return owner_id, owner_headers, recipients


def post_intent(api, headers, beneficiary_id, key, amount="10.00", currency="NGN"):
    return api.post(
        "/api/v1/transfers",
        headers={**headers, "Idempotency-Key": str(key)},
        json={"beneficiary_id": beneficiary_id, "amount": amount, "currency": currency},
    )


def test_transfer_history_is_owner_scoped_and_cursor_paged(identity_api, demo_policy):
    api, _, engine, _ = identity_api
    _, headers, recipients = setup_sender_and_recipients(
        api, engine, demo_policy, recipient_count=3
    )
    created_ids = []
    for _, beneficiary_id in recipients:
        response = post_intent(api, headers, beneficiary_id, uuid4())
        assert response.status_code == 202
        created_ids.append(response.json()["id"])

    first_page = api.get("/api/v1/transfers?limit=2", headers=headers)
    assert first_page.status_code == 200
    body = first_page.json()
    assert len(body["items"]) == 2
    assert body["next_cursor"]
    assert {item["id"] for item in body["items"]}.issubset(set(created_ids))
    assert all(item["amount"] == "10.00" for item in body["items"])
    assert all(item["currency"] == "NGN" for item in body["items"])
    assert all(item["state"] == "CREATED" for item in body["items"])
    assert all(item["completed_at"] is None for item in body["items"])
    for item in body["items"]:
        assert not {"recipient_user_id", "core_detail_id", "core_command_id"} & item.keys()

    second_page = api.get(
        "/api/v1/transfers", params={"limit": 2, "cursor": body["next_cursor"]}, headers=headers
    )
    assert second_page.status_code == 200
    assert len(second_page.json()["items"]) == 1
    assert second_page.json()["next_cursor"] is None
    assert not (
        {item["id"] for item in body["items"]}
        & {item["id"] for item in second_page.json()["items"]}
    )

    other_id, other_headers = create_user(api)
    assert other_id != UUID(created_ids[0])
    other_history = api.get("/api/v1/transfers", headers=other_headers)
    assert other_history.status_code == 200
    assert other_history.json() == {"items": [], "next_cursor": None}


def test_transfer_history_rejects_invalid_cursor(identity_api):
    api, _, _, _ = identity_api
    _, headers = create_user(api)
    response = api.get("/api/v1/transfers?cursor=not-a-cursor", headers=headers)
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "invalid_cursor"


def test_intent_canonical_amount_is_idempotent_and_never_dispatches(identity_api, demo_policy):
    api, _, engine, _ = identity_api
    owner_id, headers, recipients = setup_sender_and_recipients(api, engine, demo_policy)
    _, beneficiary_id = recipients[0]
    key = uuid4()
    api.app.dependency_overrides[get_core_adapter] = lambda: pytest.fail(
        "Stage 6A must not create a Fineract adapter"
    )

    first = post_intent(api, headers, beneficiary_id, key, "10")
    duplicate = post_intent(api, headers, beneficiary_id, key, "10.00")
    assert first.status_code == 202
    assert duplicate.status_code == 200
    assert duplicate.json()["id"] == first.json()["id"]
    assert first.json()["state"] == "CREATED"
    assert first.json()["execution_available"] is False
    assert first.json()["amount"] == "10.00"
    assert "recipient_user_id" not in first.json()
    assert "core_operation_key" not in first.json()
    fetched = api.get(f"/api/v1/transfers/{first.json()['id']}", headers=headers)
    assert fetched.json() == first.json()

    with Session(engine) as session:
        workflow = session.get(TransferWorkflow, first.json()["id"])
        assert workflow is not None
        assert workflow.sender_user_id == owner_id
        assert workflow.idempotency_key_hash != str(key)
        assert (
            session.scalar(
                select(func.count())
                .select_from(OutboxEvent)
                .where(OutboxEvent.event_type == "transfer.intent_created")
            )
            == 1
        )


def test_same_key_with_changed_recipient_or_amount_conflicts(identity_api, demo_policy):
    api, _, engine, _ = identity_api
    _, headers, recipients = setup_sender_and_recipients(api, engine, demo_policy, 2)
    first_beneficiary, second_beneficiary = recipients[0][1], recipients[1][1]
    key = uuid4()
    first = post_intent(api, headers, first_beneficiary, key)
    changed_recipient = post_intent(api, headers, second_beneficiary, key)
    changed_amount = post_intent(api, headers, first_beneficiary, key, "11.00")
    assert first.status_code == 202
    assert changed_recipient.status_code == changed_amount.status_code == 409
    assert changed_recipient.json()["error"]["code"] == "idempotency_conflict"
    with Session(engine) as session:
        assert session.scalar(select(func.count()).select_from(TransferWorkflow)) == 1


def test_idempotency_keys_are_sender_scoped_and_workflow_reads_are_owned(identity_api, demo_policy):
    api, _, engine, _ = identity_api
    api.app.state.settings.demo_tier_policy = demo_policy
    recipient_id, _ = create_user(api)
    provision_ready_user(engine, recipient_id)
    owners = []
    for _ in range(2):
        owner_id, headers = create_user(api)
        provision_ready_user(engine, owner_id)
        beneficiary = api.post(
            "/api/v1/beneficiaries",
            headers=headers,
            json={"recipient_user_id": str(recipient_id)},
        )
        assert beneficiary.status_code == 201
        owners.append((owner_id, headers, beneficiary.json()["id"]))
    key = uuid4()
    first = post_intent(api, owners[0][1], owners[0][2], key)
    second = post_intent(api, owners[1][1], owners[1][2], key)
    assert first.status_code == second.status_code == 202
    assert first.json()["id"] != second.json()["id"]
    hidden = api.get(f"/api/v1/transfers/{first.json()['id']}", headers=owners[1][1])
    assert hidden.status_code == 404
    assert hidden.json()["error"]["code"] == "transfer_not_found"


def test_concurrent_identical_intents_create_one_workflow(identity_api, demo_policy):
    api, _, engine, _ = identity_api
    _, headers, recipients = setup_sender_and_recipients(api, engine, demo_policy)
    key = uuid4()
    beneficiary_id = recipients[0][1]
    barrier = Barrier(2)

    def submit():
        barrier.wait(timeout=5)
        return post_intent(api, headers, beneficiary_id, key)

    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = list(pool.map(lambda _: submit(), range(2)))
    assert sorted(response.status_code for response in responses) == [200, 202]
    assert responses[0].json()["id"] == responses[1].json()["id"]
    with Session(engine) as session:
        assert session.scalar(select(func.count()).select_from(TransferWorkflow)) == 1


@pytest.mark.parametrize(
    ("amount", "currency"),
    [("0", "NGN"), ("-1", "NGN"), ("1.001", "NGN"), (10.0, "NGN"), ("1", "USD")],
)
def test_invalid_amount_or_currency_is_rejected(identity_api, demo_policy, amount, currency):
    api, _, engine, _ = identity_api
    _, headers, recipients = setup_sender_and_recipients(api, engine, demo_policy)
    response = post_intent(api, headers, recipients[0][1], uuid4(), amount, currency)
    assert response.status_code == 422


def test_disabled_policy_rejects_new_intent(identity_api):
    api, _, engine, _ = identity_api
    owner_id, headers = create_user(api)
    recipient_id, _ = create_user(api)
    provision_ready_user(engine, owner_id)
    provision_ready_user(engine, recipient_id)
    response = post_intent(api, headers, str(uuid4()), uuid4())
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "demo_limits_disabled"


class FakeTransferAdapter:
    def __init__(
        self,
        engine,
        *,
        lose_first_response=False,
        reject=False,
        account_failure=False,
        receipt_read_failure=False,
    ):
        self.engine = engine
        self.lose_first_response = lose_first_response
        self.reject = reject
        self.account_failure = account_failure
        self.receipt_read_failure = receipt_read_failure
        self.calls = []
        self.transactions = {}
        self.receipt = TransferReceipt(detail_id=77_123, command_id=88_234)
        self.client = SimpleNamespace(
            settings=SimpleNamespace(timeout_seconds=2, tenant="synthetic-tenant")
        )

    def get_account(self, account_id):
        if self.account_failure:
            raise CoreUnavailable()
        with Session(self.engine) as session:
            mapping = session.scalar(
                select(CoreAccountMapping).where(CoreAccountMapping.core_account_id == account_id)
            )
            assert mapping is not None
            return SimpleNamespace(
                id=mapping.core_account_id,
                client_id=mapping.core_client_id,
                product_id=mapping.product_id,
                external_id=str(mapping.external_id),
                currency=SimpleNamespace(code="NGN", decimal_places=2),
                status=SimpleNamespace(active=True),
            )

    def submit_transfer(self, **values):
        self.calls.append(values)
        if self.reject:
            raise CoreRejected()
        sender, recipient = values["sender"], values["recipient"]
        self.transactions[self.receipt.detail_id] = [
            {
                "transferAmount": values["amount"],
                "currency": {"code": values["currency"]},
                "fromAccount": {"id": sender.account_id},
                "fromClient": {"id": sender.client_id},
                "fromOffice": {"id": sender.office_id},
                "toAccount": {"id": recipient.account_id},
                "toClient": {"id": recipient.client_id},
                "toOffice": {"id": recipient.office_id},
                "transferDescription": f"credify:{values['transfer_id']}",
                "transferDate": values["on_date"].isoformat(),
                "reversed": False,
            }
        ]
        if self.lose_first_response and len(self.calls) == 1:
            raise CoreOutcomeUnknown()
        return self.receipt

    def get_transfer_transactions(self, detail_id):
        if self.receipt_read_failure:
            raise CoreUnavailable()
        return self.transactions.get(detail_id, [])


def enable_local_execution(api, policy, adapter):
    api.app.state.settings.demo_tier_policy = policy
    api.app.state.settings.transfer_execution_enabled = True
    api.app.dependency_overrides[get_transfer_core_adapter] = lambda: adapter


def execute_intent(api, headers, workflow_id, password="a strong synthetic passphrase"):
    return api.post(
        f"/api/v1/transfers/{workflow_id}/execute",
        headers=headers,
        json={"password": password},
    )


def test_execution_is_disabled_by_default(identity_api, demo_policy):
    api, _, engine, _ = identity_api
    _, headers, recipients = setup_sender_and_recipients(api, engine, demo_policy)
    workflow = post_intent(api, headers, recipients[0][1], uuid4()).json()
    response = execute_intent(api, headers, workflow["id"])
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "transfer_execution_disabled"


def test_execution_rechecks_password_and_does_not_reserve_on_failure(identity_api, demo_policy):
    api, _, engine, _ = identity_api
    _, headers, recipients = setup_sender_and_recipients(api, engine, demo_policy)
    workflow = post_intent(api, headers, recipients[0][1], uuid4()).json()
    adapter = FakeTransferAdapter(engine)
    enable_local_execution(api, demo_policy, adapter)
    response = execute_intent(api, headers, workflow["id"], password="wrong password")
    assert response.status_code == 401
    assert adapter.calls == []
    with Session(engine) as session:
        assert session.get(LimitReservation, UUID(workflow["id"])) is None


def test_execution_commits_capacity_only_after_verified_core_receipt(identity_api, demo_policy):
    api, _, engine, _ = identity_api
    owner_id, headers, recipients = setup_sender_and_recipients(api, engine, demo_policy)
    workflow = post_intent(api, headers, recipients[0][1], uuid4()).json()
    adapter = FakeTransferAdapter(engine)
    enable_local_execution(api, demo_policy, adapter)

    response = execute_intent(api, headers, workflow["id"])

    assert response.status_code == 200
    assert response.json()["state"] == "SUCCEEDED"
    assert response.json()["execution_available"] is False
    assert len(adapter.calls) == 1
    with Session(engine) as session:
        transfer = session.get(TransferWorkflow, UUID(workflow["id"]))
        capacity = session.get(LimitReservation, UUID(workflow["id"]))
        assert transfer.state == "SUCCEEDED"
        assert transfer.core_detail_id == adapter.receipt.detail_id
        assert capacity.state == "COMMITTED"
        assert capacity.user_id == owner_id


def test_lost_core_response_recovers_with_same_key_and_snapshot(identity_api, demo_policy):
    api, _, engine, _ = identity_api
    _, headers, recipients = setup_sender_and_recipients(api, engine, demo_policy)
    workflow = post_intent(api, headers, recipients[0][1], uuid4()).json()
    adapter = FakeTransferAdapter(engine, lose_first_response=True)
    enable_local_execution(api, demo_policy, adapter)

    first = execute_intent(api, headers, workflow["id"])
    assert first.status_code == 202
    assert first.json()["state"] == "OUTCOME_UNKNOWN"
    assert first.json()["reconciliation_available"] is False
    no_candidate = api.post(
        f"/api/v1/transfers/{workflow['id']}/reconcile",
        headers=headers,
        json={"password": "a strong synthetic passphrase"},
    )
    assert no_candidate.status_code == 409
    assert no_candidate.json()["error"]["code"] == "transfer_receipt_unavailable"
    assert len(adapter.calls) == 1
    with Session(engine) as session:
        pending = session.get(TransferWorkflow, UUID(workflow["id"]))
        assert pending.core_request_snapshot is not None
        assert session.get(LimitReservation, UUID(workflow["id"])).state == "UNKNOWN"

    recovered = execute_intent(api, headers, workflow["id"])

    assert recovered.status_code == 200
    assert recovered.json()["state"] == "SUCCEEDED"
    assert len(adapter.calls) == 2
    assert adapter.calls[0] == adapter.calls[1]
    with Session(engine) as session:
        assert session.get(LimitReservation, UUID(workflow["id"])).state == "COMMITTED"


def test_read_only_reconciliation_verifies_saved_receipt_without_resubmitting(
    identity_api, demo_policy
):
    api, _, engine, _ = identity_api
    _, headers, recipients = setup_sender_and_recipients(api, engine, demo_policy)
    workflow = post_intent(api, headers, recipients[0][1], uuid4()).json()
    adapter = FakeTransferAdapter(engine, receipt_read_failure=True)
    enable_local_execution(api, demo_policy, adapter)

    first = execute_intent(api, headers, workflow["id"])
    assert first.status_code == 202
    assert first.json()["state"] == "OUTCOME_UNKNOWN"
    assert first.json()["reconciliation_available"] is True
    with Session(engine) as session:
        pending = session.get(TransferWorkflow, UUID(workflow["id"]))
        assert pending.core_candidate_detail_id == adapter.receipt.detail_id
        assert pending.core_candidate_command_id == adapter.receipt.command_id
        assert session.get(LimitReservation, UUID(workflow["id"])).state == "UNKNOWN"

    adapter.receipt_read_failure = False
    adapter.account_failure = True
    reconciled = api.post(
        f"/api/v1/transfers/{workflow['id']}/reconcile",
        headers=headers,
        json={"password": "a strong synthetic passphrase"},
    )

    assert reconciled.status_code == 200
    assert reconciled.json()["state"] == "SUCCEEDED"
    assert len(adapter.calls) == 1
    with Session(engine) as session:
        transfer = session.get(TransferWorkflow, UUID(workflow["id"]))
        assert transfer.core_detail_id == adapter.receipt.detail_id
        assert transfer.core_candidate_detail_id is None
        assert session.get(LimitReservation, UUID(workflow["id"])).state == "COMMITTED"


def test_unknown_transfer_diagnostics_are_bounded_and_minimal(identity_api, demo_policy):
    api, _, engine, _ = identity_api
    _, headers, recipients = setup_sender_and_recipients(api, engine, demo_policy)
    workflow = post_intent(api, headers, recipients[0][1], uuid4()).json()
    adapter = FakeTransferAdapter(engine, lose_first_response=True)
    enable_local_execution(api, demo_policy, adapter)

    response = execute_intent(api, headers, workflow["id"])
    assert response.status_code == 202

    with Session(engine) as session:
        cases = list_unknown_transfer_cases(session, limit=10)
        assert len(cases) == 1
        case = cases[0]
        assert case.workflow_id == UUID(workflow["id"])
        assert case.state == "OUTCOME_UNKNOWN"
        assert case.lease_expired is False
        assert case.candidate_receipt_available is False
        assert case.last_error_code == "core_command_outcome_unknown"
        assert case.reservation_state == "UNKNOWN"
        assert not hasattr(case, "amount")
        assert not hasattr(case, "sender_user_id")
        with pytest.raises(ValueError, match="limit must be between"):
            list_unknown_transfer_cases(session, limit=101)


def test_definite_core_rejection_releases_unknown_capacity(identity_api, demo_policy):
    api, _, engine, _ = identity_api
    _, headers, recipients = setup_sender_and_recipients(api, engine, demo_policy)
    workflow = post_intent(api, headers, recipients[0][1], uuid4()).json()
    adapter = FakeTransferAdapter(engine, reject=True)
    enable_local_execution(api, demo_policy, adapter)

    response = execute_intent(api, headers, workflow["id"])

    assert response.status_code == 200
    assert response.json()["state"] == "REJECTED"
    with Session(engine) as session:
        assert session.get(LimitReservation, UUID(workflow["id"])).state == "RELEASED"


def test_core_account_read_failure_does_not_start_transfer(identity_api, demo_policy):
    api, _, engine, _ = identity_api
    _, headers, recipients = setup_sender_and_recipients(api, engine, demo_policy)
    workflow = post_intent(api, headers, recipients[0][1], uuid4()).json()
    adapter = FakeTransferAdapter(engine, account_failure=True)
    enable_local_execution(api, demo_policy, adapter)

    response = execute_intent(api, headers, workflow["id"])

    assert response.status_code == 503
    assert response.json()["error"]["code"] == "account_unavailable"
    assert adapter.calls == []
    with Session(engine) as session:
        transfer = session.get(TransferWorkflow, UUID(workflow["id"]))
        assert transfer.state == "CREATED"
        assert session.get(LimitReservation, UUID(workflow["id"])) is None


def test_receipt_mismatch_remains_unknown_and_keeps_capacity(identity_api, demo_policy):
    api, _, engine, _ = identity_api
    _, headers, recipients = setup_sender_and_recipients(api, engine, demo_policy)
    workflow = post_intent(api, headers, recipients[0][1], uuid4()).json()
    adapter = FakeTransferAdapter(engine)
    enable_local_execution(api, demo_policy, adapter)
    adapter.submit_transfer = lambda **values: TransferReceipt(77_123, 88_234)
    adapter.get_transfer_transactions = lambda detail_id: [
        {"transferAmount": Decimal("10.00"), "currency": {"code": "USD"}}
    ]

    response = execute_intent(api, headers, workflow["id"])

    assert response.status_code == 202
    assert response.json()["state"] == "OUTCOME_UNKNOWN"
    with Session(engine) as session:
        assert session.get(LimitReservation, UUID(workflow["id"])).state == "UNKNOWN"

    reconcile = api.post(
        f"/api/v1/transfers/{workflow['id']}/reconcile",
        headers=headers,
        json={"password": "a strong synthetic passphrase"},
    )
    assert reconcile.status_code == 202
    assert reconcile.json()["state"] == "OUTCOME_UNKNOWN"
    assert adapter.calls == []
    with Session(engine) as session:
        assert session.get(LimitReservation, UUID(workflow["id"])).state == "UNKNOWN"
