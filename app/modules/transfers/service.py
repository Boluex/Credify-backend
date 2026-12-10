import base64
import binascii
import hashlib
import json
from datetime import datetime
from decimal import Decimal
from uuid import UUID

from sqlalchemy import select, tuple_
from sqlalchemy.orm import Session

from app.core.errors import ApplicationError
from app.core.tier_policy import DemoTierPolicy, ngn_amount
from app.database.models import OutboxEvent
from app.modules.accounts.models import CoreAccountMapping, CoreOnboarding
from app.modules.beneficiaries.models import Beneficiary
from app.modules.identity.authorization import lock_authorized_actor
from app.modules.identity.models import User
from app.modules.identity.service import AuthenticatedUser
from app.modules.tiers.eligibility import current_rule
from app.modules.transfers.models import TransferWorkflow
from app.modules.transfers.schemas import (
    TransferHistoryItem,
    TransferHistoryPage,
    TransferIntentCreate,
    TransferIntentResponse,
)


def create_transfer_intent(
    session: Session,
    authenticated: AuthenticatedUser,
    request: TransferIntentCreate,
    idempotency_key: UUID,
    policy: DemoTierPolicy,
) -> tuple[TransferWorkflow, bool]:
    amount = _canonical_amount(request.amount)
    key_hash = hashlib.sha256(str(idempotency_key).encode("ascii")).hexdigest()

    with session.begin():
        # This read is intentionally unlocked; both users are then locked in UUID
        # order, and the beneficiary is reloaded under lock before a new intent.
        candidate = session.scalar(
            select(Beneficiary).where(
                Beneficiary.id == request.beneficiary_id,
                Beneficiary.owner_user_id == authenticated.user.id,
            )
        )
        initial_recipient_id = candidate.recipient_user_id if candidate is not None else None
        try:
            owner = (
                lock_authorized_actor(session, authenticated, subject_id=initial_recipient_id)
                if initial_recipient_id is not None
                else lock_authorized_actor(session, authenticated)
            )
        except ApplicationError as error:
            if error.code == "not_found":
                raise _beneficiary_unavailable() from None
            raise

        existing = session.scalar(
            select(TransferWorkflow)
            .where(
                TransferWorkflow.sender_user_id == owner.id,
                TransferWorkflow.idempotency_key_hash == key_hash,
            )
            .with_for_update()
        )
        if existing is not None:
            fingerprint = _fingerprint(
                owner.id,
                existing.recipient_user_id,
                request.beneficiary_id,
                amount,
                request.currency,
            )
            if existing.request_fingerprint != fingerprint:
                raise ApplicationError(
                    "idempotency_conflict",
                    "This idempotency key is already tied to a different request.",
                    409,
                )
            return existing, False

        if not policy.enabled:
            raise ApplicationError(
                "demo_limits_disabled", "Demo transfer intents are disabled.", 503
            )
        if owner.role != "customer":
            raise ApplicationError("forbidden", "Customer access is required.", 403)
        owner_rule = current_rule(session, owner, policy)
        if owner_rule is None:
            raise ApplicationError("tier_ineligible", "Current demo requirements are unmet.", 403)
        if amount > owner_rule.per_transfer_ngn:
            raise ApplicationError(
                "transfer_limit_exceeded", "Per-transfer demo cap exceeded.", 409
            )
        if _ready_account(session, owner.id) is None:
            raise ApplicationError("account_not_ready", "Primary account is not ready.", 409)

        beneficiary = session.scalar(
            select(Beneficiary)
            .where(
                Beneficiary.id == request.beneficiary_id,
                Beneficiary.owner_user_id == owner.id,
            )
            .with_for_update()
        )
        if beneficiary is None or beneficiary.recipient_user_id != initial_recipient_id:
            raise _beneficiary_unavailable()
        recipient = session.get(User, beneficiary.recipient_user_id, populate_existing=True)
        if (
            recipient is None
            or recipient.id == owner.id
            or recipient.role != "customer"
            or not recipient.is_active
            or recipient.is_locked
            or current_rule(session, recipient, policy) is None
            or _ready_account(session, recipient.id) is None
        ):
            raise _beneficiary_unavailable()

        fingerprint = _fingerprint(owner.id, recipient.id, beneficiary.id, amount, request.currency)
        row = TransferWorkflow(
            sender_user_id=owner.id,
            recipient_user_id=recipient.id,
            beneficiary_id=beneficiary.id,
            amount=amount,
            currency=request.currency,
            idempotency_key_hash=key_hash,
            request_fingerprint=fingerprint,
            state="CREATED",
            revision=1,
        )
        session.add(row)
        session.flush()
        session.add(
            OutboxEvent(
                event_type="transfer.intent_created",
                aggregate_type="transfer",
                aggregate_id=row.id,
                topic="credify.transfer.events",
                payload={"workflow_id": str(row.id), "state": row.state, "revision": row.revision},
            )
        )
        return row, True


def get_transfer_intent(session: Session, owner_id: UUID, workflow_id: UUID) -> TransferWorkflow:
    row = session.scalar(
        select(TransferWorkflow).where(
            TransferWorkflow.id == workflow_id,
            TransferWorkflow.sender_user_id == owner_id,
        )
    )
    if row is None:
        raise ApplicationError("transfer_not_found", "Transfer intent not found.", 404)
    return row


def list_transfer_history(
    session: Session, owner_id: UUID, *, limit: int, cursor: str | None
) -> TransferHistoryPage:
    statement = select(TransferWorkflow).where(TransferWorkflow.sender_user_id == owner_id)
    if cursor is not None:
        created_at, workflow_id = _decode_history_cursor(cursor)
        statement = statement.where(
            tuple_(TransferWorkflow.created_at, TransferWorkflow.id) < (created_at, workflow_id)
        )
    rows = session.scalars(
        statement.order_by(TransferWorkflow.created_at.desc(), TransferWorkflow.id.desc()).limit(
            limit + 1
        )
    ).all()
    has_more = len(rows) > limit
    rows = rows[:limit]
    items = [
        TransferHistoryItem(
            id=row.id,
            beneficiary_id=row.beneficiary_id,
            amount=format(row.amount, ".2f"),
            currency="NGN",
            state=row.state,
            created_at=row.created_at,
            completed_at=row.completed_at,
        )
        for row in rows
    ]
    next_cursor = _encode_history_cursor(rows[-1]) if has_more and rows else None
    return TransferHistoryPage(items=items, next_cursor=next_cursor)


def _encode_history_cursor(row: TransferWorkflow) -> str:
    raw = json.dumps(
        {"created_at": row.created_at.isoformat(), "id": str(row.id)},
        sort_keys=True,
        separators=(",", ":"),
    ).encode("ascii")
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def _decode_history_cursor(cursor: str) -> tuple[datetime, UUID]:
    try:
        if not cursor or len(cursor) > 512:
            raise ValueError
        raw = base64.b64decode(cursor + "=" * (-len(cursor) % 4), altchars=b"-_", validate=True)
        value = json.loads(raw)
        if not isinstance(value, dict) or set(value) != {"created_at", "id"}:
            raise ValueError
        created_at = datetime.fromisoformat(value["created_at"])
        workflow_id = UUID(value["id"])
        if created_at.tzinfo is None:
            raise ValueError
        return created_at, workflow_id
    except (binascii.Error, TypeError, ValueError, json.JSONDecodeError):
        raise ApplicationError(
            "invalid_cursor", "Transfer history cursor is invalid.", 422
        ) from None


def _ready_account(session: Session, user_id: UUID) -> CoreAccountMapping | None:
    onboarding = session.get(CoreOnboarding, user_id)
    if onboarding is None or onboarding.state != "READY":
        return None
    return session.scalar(
        select(CoreAccountMapping).where(
            CoreAccountMapping.user_id == user_id,
            CoreAccountMapping.purpose == "primary_wallet",
            CoreAccountMapping.currency == "NGN",
        )
    )


def _canonical_amount(value: str) -> Decimal:
    try:
        return ngn_amount(value)
    except (ValueError, ArithmeticError):
        raise ApplicationError(
            "invalid_amount", "Use a positive two-decimal NGN amount.", 422
        ) from None


def _fingerprint(
    sender_id: UUID,
    recipient_id: UUID,
    beneficiary_id: UUID,
    amount: Decimal,
    currency: str,
) -> str:
    canonical = {
        "version": 1,
        "sender_id": str(sender_id),
        "recipient_id": str(recipient_id),
        "beneficiary_id": str(beneficiary_id),
        "amount": format(amount, ".2f"),
        "currency": currency,
    }
    encoded = json.dumps(canonical, sort_keys=True, separators=(",", ":")).encode("ascii")
    return hashlib.sha256(encoded).hexdigest()


def transfer_intent_response(
    row: TransferWorkflow, *, execution_enabled: bool = False
) -> TransferIntentResponse:
    return TransferIntentResponse(
        id=row.id,
        beneficiary_id=row.beneficiary_id,
        amount=format(row.amount, ".2f"),
        currency="NGN",
        state=row.state,
        execution_available=execution_enabled
        and row.state in {"CREATED", "SUBMITTING", "OUTCOME_UNKNOWN"},
        reconciliation_available=(
            row.state == "OUTCOME_UNKNOWN" and row.core_candidate_detail_id is not None
        ),
        created_at=row.created_at,
    )


def _beneficiary_unavailable() -> ApplicationError:
    return ApplicationError("beneficiary_unavailable", "This recipient is unavailable.", 404)
