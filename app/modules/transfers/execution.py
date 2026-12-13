import hashlib
import json
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import ApplicationError
from app.core.tier_policy import DemoTierPolicy, business_day
from app.database.models import OutboxEvent
from app.integrations.fineract.adapter import AccountReference, CoreBankingAdapter, TransferReceipt
from app.integrations.fineract.errors import CoreBankingError, CoreOutcomeUnknown, CoreRejected
from app.modules.accounts.models import CoreAccountMapping, CoreCustomerMapping, CoreOnboarding
from app.modules.beneficiaries.models import Beneficiary
from app.modules.identity.authorization import lock_authorized_actor
from app.modules.identity.models import User
from app.modules.identity.passwords import PasswordSecurity
from app.modules.identity.service import AuthenticatedUser
from app.modules.shield.service import require_supported_controls
from app.modules.tiers import reservations
from app.modules.tiers.eligibility import current_rule
from app.modules.tiers.models import LimitReservation
from app.modules.transfers.models import TransferWorkflow

CORE_MAX_AMOUNT = Decimal("999999999999.99")
EXECUTION_LEASE_MARGIN_SECONDS = 10


def execute_transfer(
    session: Session,
    authenticated: AuthenticatedUser,
    workflow_id: UUID,
    password: str,
    adapter: CoreBankingAdapter,
    passwords: PasswordSecurity,
    policy: DemoTierPolicy,
) -> TransferWorkflow:
    """Submit/recover one immutable Core command, then persist its verified receipt."""
    recipient_id = _recipient_id(session, authenticated.user.id, workflow_id)
    with session.begin():
        owner = lock_authorized_actor(session, authenticated, subject_id=recipient_id)
        workflow = _locked_workflow(session, owner.id, workflow_id)
        if workflow.state in {"SUCCEEDED", "REJECTED"}:
            return workflow
        if workflow.state == "SUBMITTING" and workflow.lease_expires_at > datetime.now(UTC):
            return workflow
        _verify_step_up(passwords, password, owner.password_hash)
        require_supported_controls(session, owner.id)
        recipient = _check_users_and_beneficiary(session, owner, workflow, policy)
        sender_account, sender_customer, recipient_account, recipient_customer = _ready_accounts(
            session, owner.id, recipient.id
        )
        if workflow.amount > CORE_MAX_AMOUNT:
            raise ApplicationError(
                "transfer_limit_exceeded", "Transfer amount exceeds the Core limit.", 409
            )
        snapshot_date = (
            date.fromisoformat(workflow.core_request_snapshot["on_date"])
            if workflow.core_request_snapshot is not None
            else business_day(datetime.now(UTC))
        )
        candidate = _core_snapshot(
            workflow,
            sender_account,
            sender_customer.office_id,
            recipient_account,
            recipient_customer.office_id,
            snapshot_date,
        )
        if workflow.core_request_snapshot is not None:
            if (
                _snapshot_fingerprint(workflow.core_request_snapshot)
                != workflow.core_request_fingerprint
            ):
                raise _outcome_unavailable()
            if workflow.core_request_snapshot != candidate:
                raise ApplicationError(
                    "transfer_mapping_changed",
                    "Transfer account details changed; support review is required.",
                    409,
                )

    # Check the authoritative Core accounts without holding SQL locks over HTTP.
    snapshot = workflow.core_request_snapshot or candidate
    try:
        _validate_core_accounts(adapter, snapshot)
    except CoreBankingError:
        raise ApplicationError(
            "account_unavailable", "A transfer account is temporarily unavailable.", 503
        ) from None

    with session.begin():
        owner = lock_authorized_actor(session, authenticated, subject_id=recipient_id)
        workflow = _locked_workflow(session, owner.id, workflow_id)
        if workflow.state in {"SUCCEEDED", "REJECTED"}:
            return workflow
        if workflow.state == "SUBMITTING" and workflow.lease_expires_at > datetime.now(UTC):
            return workflow
        _verify_step_up(passwords, password, owner.password_hash)
        require_supported_controls(session, owner.id)
        recipient = _check_users_and_beneficiary(session, owner, workflow, policy)
        sender_account, sender_customer, recipient_account, recipient_customer = _ready_accounts(
            session, owner.id, recipient.id
        )
        confirmed_snapshot = _core_snapshot(
            workflow,
            sender_account,
            sender_customer.office_id,
            recipient_account,
            recipient_customer.office_id,
            date.fromisoformat(snapshot["on_date"]),
        )
        if confirmed_snapshot != snapshot:
            raise ApplicationError(
                "transfer_mapping_changed",
                "Transfer account details changed; support review is required.",
                409,
            )

        if workflow.state == "CREATED":
            reservations.reserve_capacity(
                session, owner.id, workflow.id, workflow.amount, workflow.currency, policy
            )
            reservations.begin_dispatch(session, owner.id, workflow.id, policy)
            workflow.core_request_snapshot = snapshot
            workflow.core_request_fingerprint = _snapshot_fingerprint(snapshot)
            workflow.first_submitted_at = datetime.now(UTC)
        else:
            capacity = session.get(LimitReservation, workflow.id, populate_existing=True)
            if capacity is None or capacity.state != "UNKNOWN":
                raise _outcome_unavailable()
        now = datetime.now(UTC)
        workflow.state = "SUBMITTING"
        workflow.last_submitted_at = now
        workflow.lease_expires_at = now + timedelta(
            seconds=2 * adapter.client.settings.timeout_seconds + EXECUTION_LEASE_MARGIN_SECONDS
        )
        workflow.last_error_code = None
        workflow.revision += 1
        _event(session, workflow, "transfer.submitting")

    receipt: TransferReceipt | None = None
    try:
        # A claimed dispatch can outlive its first database transaction. Keep
        # both principals locked through the Core call so Emergency Lock either
        # wins before submission or waits for this in-flight submission.
        with Session(bind=session.get_bind()) as dispatch_session:
            with dispatch_session.begin():
                lock_authorized_actor(dispatch_session, authenticated, subject_id=recipient.id)
                require_supported_controls(dispatch_session, owner.id)
                receipt = adapter.submit_transfer(**_adapter_arguments(workflow, snapshot))
                if not _receipt_matches(adapter, workflow, snapshot, receipt):
                    raise CoreOutcomeUnknown()
    except ApplicationError:
        return _record_unknown(session, owner.id, workflow.id, "dispatch_authorization_lost")
    except CoreRejected:
        return _record_rejection(session, owner.id, workflow.id)
    except CoreBankingError as error:
        return _record_unknown(session, owner.id, workflow.id, error.code, receipt)
    except Exception:
        _record_unknown(session, owner.id, workflow.id, "core_outcome_unknown", receipt)
        raise ApplicationError(
            "transfer_outcome_unknown",
            "Transfer outcome is being checked. Do not create a new transfer.",
            503,
        ) from None

    return _record_success(session, owner.id, recipient.id, workflow.id, receipt)


def reconcile_known_receipt(
    session: Session,
    authenticated: AuthenticatedUser,
    workflow_id: UUID,
    password: str,
    adapter: CoreBankingAdapter,
    passwords: PasswordSecurity,
) -> TransferWorkflow:
    """Read and verify a previously observed receipt; never submit another Core command."""
    with session.begin():
        owner = lock_authorized_actor(session, authenticated)
        workflow = _locked_workflow(session, owner.id, workflow_id)
        _verify_step_up(passwords, password, owner.password_hash)
        if owner.role != "customer":
            raise ApplicationError("forbidden", "Customer access is required.", 403)
        if workflow.state == "SUCCEEDED":
            return workflow
        if (
            workflow.state != "OUTCOME_UNKNOWN"
            or workflow.core_candidate_detail_id is None
            or workflow.core_request_snapshot is None
            or _snapshot_fingerprint(workflow.core_request_snapshot)
            != workflow.core_request_fingerprint
        ):
            raise ApplicationError(
                "transfer_receipt_unavailable",
                "No saved Core receipt is available for read-only recovery.",
                409,
            )
        recipient_id = workflow.recipient_user_id
        snapshot = workflow.core_request_snapshot
        receipt = TransferReceipt(
            detail_id=workflow.core_candidate_detail_id,
            command_id=workflow.core_candidate_command_id,
        )

    try:
        verified = _receipt_matches(adapter, workflow, snapshot, receipt)
    except CoreBankingError:
        raise ApplicationError(
            "transfer_outcome_unknown",
            "Transfer outcome is still being checked. Do not create a new transfer.",
            503,
        ) from None
    if not verified:
        return workflow
    return _record_success(session, owner.id, recipient_id, workflow.id, receipt)


def _recipient_id(session: Session, owner_id: UUID, workflow_id: UUID) -> UUID:
    with session.begin():
        recipient_id = session.scalar(
            select(TransferWorkflow.recipient_user_id).where(
                TransferWorkflow.id == workflow_id,
                TransferWorkflow.sender_user_id == owner_id,
            )
        )
    if recipient_id is None:
        raise _not_found()
    return recipient_id


def _locked_workflow(session: Session, owner_id: UUID, workflow_id: UUID) -> TransferWorkflow:
    workflow = session.scalar(
        select(TransferWorkflow)
        .where(
            TransferWorkflow.id == workflow_id,
            TransferWorkflow.sender_user_id == owner_id,
        )
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if workflow is None:
        raise _not_found()
    return workflow


def _verify_step_up(passwords: PasswordSecurity, password: str, password_hash: str) -> None:
    if not passwords.verify(password, password_hash):
        raise ApplicationError("invalid_credentials", "Invalid credentials.", 401)


def _check_users_and_beneficiary(
    session: Session,
    owner: User,
    workflow: TransferWorkflow,
    policy: DemoTierPolicy,
) -> User:
    if not policy.enabled:
        raise ApplicationError("demo_limits_disabled", "Demo transfer execution is disabled.", 503)
    if owner.role != "customer" or current_rule(session, owner, policy) is None:
        raise ApplicationError("tier_ineligible", "Current demo requirements are unmet.", 403)
    beneficiary = session.scalar(
        select(Beneficiary)
        .where(
            Beneficiary.id == workflow.beneficiary_id,
            Beneficiary.owner_user_id == owner.id,
            Beneficiary.recipient_user_id == workflow.recipient_user_id,
        )
        .with_for_update()
    )
    if beneficiary is None:
        raise ApplicationError("beneficiary_unavailable", "This recipient is unavailable.", 404)
    recipient = session.get(User, workflow.recipient_user_id, populate_existing=True)
    if (
        recipient is None
        or recipient.role != "customer"
        or not recipient.is_active
        or recipient.is_locked
        or current_rule(session, recipient, policy) is None
    ):
        raise ApplicationError("beneficiary_unavailable", "This recipient is unavailable.", 404)
    return recipient


def _ready_accounts(
    session: Session, sender_id: UUID, recipient_id: UUID
) -> tuple[CoreAccountMapping, CoreCustomerMapping, CoreAccountMapping, CoreCustomerMapping]:
    accounts: list[tuple[CoreAccountMapping, CoreCustomerMapping]] = []
    for user_id in (sender_id, recipient_id):
        onboarding = session.get(CoreOnboarding, user_id, populate_existing=True)
        customer = session.get(CoreCustomerMapping, user_id, populate_existing=True)
        account = session.scalar(
            select(CoreAccountMapping)
            .where(
                CoreAccountMapping.user_id == user_id,
                CoreAccountMapping.purpose == "primary_wallet",
                CoreAccountMapping.currency == "NGN",
            )
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if (
            onboarding is None
            or onboarding.state != "READY"
            or customer is None
            or account is None
            or account.tenant != customer.tenant
            or account.core_client_id != customer.core_client_id
        ):
            raise ApplicationError("account_not_ready", "A transfer account is not ready.", 409)
        accounts.append((account, customer))
    return accounts[0][0], accounts[0][1], accounts[1][0], accounts[1][1]


def _core_snapshot(
    workflow: TransferWorkflow,
    sender: CoreAccountMapping,
    sender_office_id: int,
    recipient: CoreAccountMapping,
    recipient_office_id: int,
    on_date: date,
) -> dict[str, Any]:
    if sender.tenant != recipient.tenant:
        raise ApplicationError("account_not_ready", "Transfer accounts are unavailable.", 409)
    return {
        "tenant": sender.tenant,
        "sender": {
            "office_id": _positive_core_id(sender_office_id),
            "client_id": _positive_core_id(sender.core_client_id),
            "account_id": _positive_core_id(sender.core_account_id),
            "product_id": _positive_core_id(sender.product_id),
            "external_id": str(sender.external_id),
        },
        "recipient": {
            "office_id": _positive_core_id(recipient_office_id),
            "client_id": _positive_core_id(recipient.core_client_id),
            "account_id": _positive_core_id(recipient.core_account_id),
            "product_id": _positive_core_id(recipient.product_id),
            "external_id": str(recipient.external_id),
        },
        "amount": format(workflow.amount, ".2f"),
        "currency": workflow.currency,
        "on_date": on_date.isoformat(),
        "transfer_id": str(workflow.id),
        "operation_key": str(workflow.core_operation_key),
    }


def _positive_core_id(value: int) -> int:
    if type(value) is not int or value <= 0:
        raise ApplicationError("account_not_ready", "A transfer account is not ready.", 409)
    return value


def _snapshot_fingerprint(snapshot: dict[str, Any]) -> str:
    encoded = json.dumps(snapshot, sort_keys=True, separators=(",", ":")).encode("ascii")
    return hashlib.sha256(encoded).hexdigest()


def _adapter_arguments(workflow: TransferWorkflow, snapshot: dict[str, Any]) -> dict[str, Any]:
    try:
        if snapshot["transfer_id"] != str(workflow.id):
            raise ValueError
        if snapshot["operation_key"] != str(workflow.core_operation_key):
            raise ValueError
        if snapshot["amount"] != format(workflow.amount, ".2f") or snapshot["currency"] != "NGN":
            raise ValueError
        return {
            "sender": _core_reference(snapshot["sender"]),
            "recipient": _core_reference(snapshot["recipient"]),
            "amount": Decimal(snapshot["amount"]),
            "currency": snapshot["currency"],
            "on_date": date.fromisoformat(snapshot["on_date"]),
            "transfer_id": workflow.id,
            "operation_key": workflow.core_operation_key,
        }
    except (KeyError, TypeError, ValueError):
        raise _outcome_unavailable() from None


def _validate_core_accounts(adapter: CoreBankingAdapter, snapshot: dict[str, Any]) -> None:
    try:
        if snapshot["tenant"] != adapter.client.settings.tenant:
            raise ApplicationError("account_not_ready", "Transfer accounts are unavailable.", 409)
        for side in ("sender", "recipient"):
            reference = _core_reference(snapshot[side])
            account = adapter.get_account(reference.account_id)
            if (
                account.id != reference.account_id
                or account.client_id != reference.client_id
                or account.product_id != snapshot[side]["product_id"]
                or account.external_id != snapshot[side]["external_id"]
                or account.currency.code != "NGN"
                or account.currency.decimal_places != 2
                or not account.status.active
            ):
                raise CoreOutcomeUnknown()
    except CoreBankingError:
        raise
    except (KeyError, TypeError, ValueError):
        raise _outcome_unavailable() from None


def _receipt_matches(
    adapter: CoreBankingAdapter,
    workflow: TransferWorkflow,
    snapshot: dict[str, Any],
    receipt: TransferReceipt,
) -> bool:
    rows = adapter.get_transfer_transactions(receipt.detail_id)
    if len(rows) != 1:
        return False
    item = rows[0]
    try:
        sender = snapshot["sender"]
        recipient = snapshot["recipient"]
        return (
            Decimal(item["transferAmount"]) == Decimal(snapshot["amount"])
            and item["currency"]["code"] == "NGN"
            and _core_id_matches(item["fromAccount"], sender["account_id"])
            and _core_id_matches(item["fromClient"], sender["client_id"])
            and _core_id_matches(item["fromOffice"], sender["office_id"])
            and _core_id_matches(item["toAccount"], recipient["account_id"])
            and _core_id_matches(item["toClient"], recipient["client_id"])
            and _core_id_matches(item["toOffice"], recipient["office_id"])
            and item["transferDescription"] == f"credify:{workflow.id}"
            and _same_core_date(item["transferDate"], date.fromisoformat(snapshot["on_date"]))
            and item["reversed"] is False
        )
    except (KeyError, InvalidOperation, TypeError, ValueError):
        return False


def _core_reference(value: dict[str, Any]) -> AccountReference:
    return AccountReference(
        office_id=value["office_id"],
        client_id=value["client_id"],
        account_id=value["account_id"],
    )


def _same_core_date(value: object, expected: date) -> bool:
    if isinstance(value, str):
        try:
            return date.fromisoformat(value) == expected
        except ValueError:
            return False
    if isinstance(value, list) and len(value) == 3 and all(type(part) is int for part in value):
        return value == [expected.year, expected.month, expected.day]
    return False


def _core_id_matches(value: object, expected: int) -> bool:
    return isinstance(value, dict) and type(value.get("id")) is int and value["id"] == expected


def _record_success(
    session: Session,
    owner_id: UUID,
    recipient_id: UUID,
    workflow_id: UUID,
    receipt: TransferReceipt,
) -> TransferWorkflow:
    with session.begin():
        _lock_users_for_recovery(session, owner_id, recipient_id)
        workflow = _locked_workflow(session, owner_id, workflow_id)
        if workflow.state == "SUCCEEDED":
            if workflow.core_detail_id != receipt.detail_id:
                raise _outcome_unavailable()
            return workflow
        if workflow.state not in {"SUBMITTING", "OUTCOME_UNKNOWN"}:
            raise _outcome_unavailable()
        capacity = session.get(LimitReservation, workflow.id, populate_existing=True)
        if capacity is None or capacity.state != "UNKNOWN":
            raise _outcome_unavailable()
        reservations.commit_capacity(session, owner_id, workflow.id)
        now = datetime.now(UTC)
        workflow.state = "SUCCEEDED"
        workflow.core_detail_id = receipt.detail_id
        workflow.core_command_id = receipt.command_id
        workflow.core_candidate_detail_id = None
        workflow.core_candidate_command_id = None
        workflow.completed_at = now
        workflow.updated_at = now
        workflow.lease_expires_at = None
        workflow.last_error_code = None
        workflow.revision += 1
        _event(session, workflow, "transfer.succeeded")
        return workflow


def _record_rejection(session: Session, owner_id: UUID, workflow_id: UUID) -> TransferWorkflow:
    recipient_id = _recipient_id(session, owner_id, workflow_id)
    with session.begin():
        _lock_users_for_recovery(session, owner_id, recipient_id)
        workflow = _locked_workflow(session, owner_id, workflow_id)
        if workflow.state == "REJECTED":
            return workflow
        if workflow.state not in {"SUBMITTING", "OUTCOME_UNKNOWN"}:
            raise _outcome_unavailable()
        reservations.reject_capacity(session, owner_id, workflow.id)
        now = datetime.now(UTC)
        workflow.state = "REJECTED"
        workflow.completed_at = now
        workflow.updated_at = now
        workflow.lease_expires_at = None
        workflow.last_error_code = CoreRejected.code
        workflow.revision += 1
        _event(session, workflow, "transfer.rejected")
        return workflow


def _record_unknown(
    session: Session,
    owner_id: UUID,
    workflow_id: UUID,
    error_code: str,
    candidate: TransferReceipt | None = None,
) -> TransferWorkflow:
    with session.begin():
        workflow = _locked_workflow(session, owner_id, workflow_id)
        if workflow.state == "SUCCEEDED":
            return workflow
        if workflow.state == "SUBMITTING":
            now = datetime.now(UTC)
            workflow.state = "OUTCOME_UNKNOWN"
            workflow.lease_expires_at = None
            workflow.updated_at = now
            workflow.last_error_code = error_code[:64]
            if (
                isinstance(candidate, TransferReceipt)
                and type(candidate.detail_id) is int
                and 0 < candidate.detail_id <= 9_223_372_036_854_775_807
            ):
                workflow.core_candidate_detail_id = candidate.detail_id
                if (
                    candidate.command_id is None
                    or type(candidate.command_id) is int
                    and 0 < candidate.command_id <= 9_223_372_036_854_775_807
                ):
                    workflow.core_candidate_command_id = candidate.command_id
            workflow.revision += 1
            _event(session, workflow, "transfer.outcome_unknown")
        return workflow


def _lock_users_for_recovery(session: Session, owner_id: UUID, recipient_id: UUID) -> None:
    users = session.scalars(
        select(User)
        .where(User.id.in_({owner_id, recipient_id}))
        .order_by(User.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).all()
    if len(users) != 2:
        raise _outcome_unavailable()


def _event(session: Session, workflow: TransferWorkflow, event_type: str) -> None:
    session.add(
        OutboxEvent(
            event_type=event_type,
            aggregate_type="transfer",
            aggregate_id=workflow.id,
            topic="credify.transfer.events",
            payload={
                "workflow_id": str(workflow.id),
                "state": workflow.state,
                "revision": workflow.revision,
            },
        )
    )


def _not_found() -> ApplicationError:
    return ApplicationError("transfer_not_found", "Transfer intent not found.", 404)


def _outcome_unavailable() -> ApplicationError:
    return ApplicationError(
        "transfer_outcome_unknown",
        "Transfer outcome is being checked. Do not create a new transfer.",
        503,
    )
