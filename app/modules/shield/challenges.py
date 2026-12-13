import hashlib
import json
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import ApplicationError
from app.core.tier_policy import ngn_amount
from app.database.models import OutboxEvent
from app.modules.identity.authorization import lock_authorized_actor
from app.modules.identity.passwords import PasswordSecurity
from app.modules.identity.service import AuthenticatedUser
from app.modules.shield.models import ShieldChallenge, ShieldSettings
from app.modules.shield.rules import evaluate_configured_rules
from app.modules.shield.schemas import ChallengeConfirmRequest, ChallengeResponse
from app.modules.shield.service import CONTROL_FIELDS
from app.modules.transfers.models import TransferWorkflow

CHALLENGE_LIFETIME = timedelta(minutes=5)
POLICY_VERSION = "shield-v1"


def issue_challenge(
    session: Session,
    authenticated: AuthenticatedUser,
    workflow_id: UUID,
    password: str,
    passwords: PasswordSecurity,
) -> ChallengeResponse:
    with session.begin():
        recipient_id = _recipient_id(session, authenticated.user.id, workflow_id)
        owner = lock_authorized_actor(session, authenticated, subject_id=recipient_id)
        _check_customer_and_password(owner, password, passwords)
        workflow = _workflow(session, owner.id, workflow_id)
        if (
            workflow.state != "CREATED"
            or workflow.beneficiary_id is None
            or workflow.recipient_user_id != recipient_id
        ):
            raise _unavailable()
        settings = session.get(ShieldSettings, owner.id, populate_existing=True)
        if settings is None or not any(getattr(settings, name) for name in CONTROL_FIELDS):
            raise ApplicationError("shield_not_enabled", "No Shield control is enabled.", 409)
        now = datetime.now(UTC)
        for previous in session.scalars(
            select(ShieldChallenge)
            .where(ShieldChallenge.workflow_id == workflow.id, ShieldChallenge.status == "PENDING")
            .with_for_update()
        ):
            previous.status = "INVALIDATED"
        signals = [
            vars(signal) for signal in evaluate_configured_rules(settings, workflow.amount, now)
        ]
        challenge = ShieldChallenge(
            workflow_id=workflow.id,
            owner_id=owner.id,
            recipient_id=recipient_id,
            beneficiary_id=workflow.beneficiary_id,
            amount=workflow.amount,
            currency=workflow.currency,
            transfer_digest=_transfer_digest(workflow),
            settings_digest=_settings_digest(settings),
            policy_version=POLICY_VERSION,
            signals=signals,
            decision="VERIFICATION_UNAVAILABLE",
            status="PENDING",
            expires_at=now + CHALLENGE_LIFETIME,
        )
        session.add(challenge)
        session.flush()
        _event(session, challenge, "risk.challenge_issued")
        return _response(challenge)


def confirm_details(
    session: Session,
    authenticated: AuthenticatedUser,
    workflow_id: UUID,
    challenge_id: UUID,
    request: ChallengeConfirmRequest,
    passwords: PasswordSecurity,
) -> ChallengeResponse:
    outcome: ApplicationError | None = None
    with session.begin():
        recipient_id = _recipient_id(session, authenticated.user.id, workflow_id)
        owner = lock_authorized_actor(session, authenticated, subject_id=recipient_id)
        _check_customer_and_password(owner, request.password.get_secret_value(), passwords)
        workflow = _workflow(session, owner.id, workflow_id)
        challenge = session.scalar(
            select(ShieldChallenge)
            .where(
                ShieldChallenge.id == challenge_id,
                ShieldChallenge.workflow_id == workflow_id,
                ShieldChallenge.owner_id == owner.id,
            )
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if challenge is None or challenge.status != "PENDING":
            raise _unavailable()
        now = datetime.now(UTC)
        settings = session.get(ShieldSettings, owner.id, populate_existing=True)
        if challenge.expires_at <= now:
            challenge.status = "EXPIRED"
            outcome = ApplicationError("shield_challenge_expired", "Challenge expired.", 409)
        elif (
            workflow.state != "CREATED"
            or workflow.recipient_user_id != recipient_id
            or challenge.recipient_id != recipient_id
            or settings is None
            or challenge.transfer_digest != _transfer_digest(workflow)
            or challenge.settings_digest != _settings_digest(settings)
            or challenge.policy_version != POLICY_VERSION
        ):
            challenge.status = "INVALIDATED"
            outcome = ApplicationError(
                "shield_challenge_invalid", "Challenge is no longer valid.", 409
            )
        elif (
            workflow.beneficiary_id != request.beneficiary_id
            or challenge.beneficiary_id != request.beneficiary_id
            or workflow.currency != request.currency
            or challenge.currency != request.currency
            or not _same_amount(workflow.amount, request.amount)
            or challenge.amount != workflow.amount
        ):
            outcome = ApplicationError("shield_details_mismatch", "Transfer details differ.", 409)
        else:
            challenge.status = "CONFIRMED"
            challenge.confirmed_at = now
            _event(session, challenge, "risk.details_confirmed")
        response = _response(challenge)
    if outcome is not None:
        raise outcome
    return response


def _recipient_id(session: Session, owner_id: UUID, workflow_id: UUID) -> UUID:
    recipient_id = session.scalar(
        select(TransferWorkflow.recipient_user_id).where(
            TransferWorkflow.id == workflow_id, TransferWorkflow.sender_user_id == owner_id
        )
    )
    if recipient_id is None:
        raise _unavailable()
    return recipient_id


def _workflow(session: Session, owner_id: UUID, workflow_id: UUID) -> TransferWorkflow:
    workflow = session.scalar(
        select(TransferWorkflow)
        .where(TransferWorkflow.id == workflow_id, TransferWorkflow.sender_user_id == owner_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if workflow is None:
        raise _unavailable()
    return workflow


def _check_customer_and_password(owner, password: str, passwords: PasswordSecurity) -> None:
    if owner.role != "customer":
        raise ApplicationError("forbidden", "Customer access is required.", 403)
    if not passwords.verify(password, owner.password_hash):
        raise ApplicationError("invalid_credentials", "Invalid credentials.", 401)


def _same_amount(expected: Decimal, supplied: str) -> bool:
    try:
        return ngn_amount(supplied) == expected
    except (ValueError, ArithmeticError):
        return False


def _digest(value: dict) -> str:
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


def _transfer_digest(workflow: TransferWorkflow) -> str:
    return _digest(
        {
            "workflow_id": str(workflow.id),
            "owner_id": str(workflow.sender_user_id),
            "recipient_id": str(workflow.recipient_user_id),
            "beneficiary_id": str(workflow.beneficiary_id),
            "amount": format(workflow.amount, ".2f"),
            "currency": workflow.currency,
            "request_fingerprint": workflow.request_fingerprint,
        }
    )


def _settings_digest(settings: ShieldSettings) -> str:
    return _digest(
        {
            "policy_version": POLICY_VERSION,
            "enabled": {name: getattr(settings, name) for name in CONTROL_FIELDS},
            "night_start_local": settings.night_start_local.isoformat()
            if settings.night_start_local
            else None,
            "night_end_local": settings.night_end_local.isoformat()
            if settings.night_end_local
            else None,
            "large_threshold_ngn": format(settings.large_threshold_ngn, ".2f")
            if settings.large_threshold_ngn is not None
            else None,
            "revision": settings.revision,
        }
    )


def _event(session: Session, challenge: ShieldChallenge, event_type: str) -> None:
    session.add(
        OutboxEvent(
            event_type=event_type,
            aggregate_type="shield_challenge",
            aggregate_id=challenge.id,
            topic="credify.risk.events",
            payload={"challenge_id": str(challenge.id), "workflow_id": str(challenge.workflow_id)},
        )
    )


def _response(challenge: ShieldChallenge) -> ChallengeResponse:
    return ChallengeResponse(
        id=challenge.id,
        workflow_id=challenge.workflow_id,
        status=challenge.status,
        decision=challenge.decision,
        expires_at=challenge.expires_at,
        signals=challenge.signals,
    )


def _unavailable() -> ApplicationError:
    return ApplicationError("shield_challenge_unavailable", "Challenge unavailable.", 404)
