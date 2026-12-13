"""Local operations duty grants and read-only unresolved-case access."""

from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import or_, select, update
from sqlalchemy.orm import Session

from app.core.errors import ApplicationError
from app.database.models import OutboxEvent
from app.modules.accounts.models import CoreCustomerMapping, CoreOnboarding
from app.modules.beneficiaries.models import Beneficiary
from app.modules.identity.authorization import lock_authorized_actor
from app.modules.identity.models import (
    AuthSession,
    OperationsAccessAudit,
    OperationsGrant,
    OperationsGrantAudit,
    User,
)
from app.modules.identity.service import AuthenticatedUser
from app.modules.kyc.models import KycSubmission
from app.modules.transfers.models import TransferWorkflow
from app.modules.transfers.operations import UnknownTransferCase, list_unknown_transfer_cases

OPERATIONS_DUTIES = ("case_maker", "case_checker")


def change_operations_grant(session: Session, subject_id: UUID, *, duty: str | None) -> bool:
    """Operator-only helper. A grant converts a pristine customer into operations staff."""
    if duty is not None and duty not in OPERATIONS_DUTIES:
        raise ValueError("unsupported operations duty")
    with session.begin():
        user = session.scalar(
            select(User)
            .where(User.id == subject_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if user is None:
            raise ApplicationError("not_found", "User not found.", 404)
        grant = session.scalar(
            select(OperationsGrant)
            .where(OperationsGrant.user_id == subject_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if duty is None:
            if grant is None or grant.revoked_at is not None:
                return False
            action = "revoked"
            recorded_duty = grant.duty
            grant.revoked_at = datetime.now(UTC)
        else:
            if not user.is_active or user.is_locked or user.role not in {"customer", "operations"}:
                raise ApplicationError("grant_denied", "Operations grant unavailable.", 409)
            if grant is not None and grant.revoked_at is None:
                if grant.duty == duty:
                    return False
                raise ApplicationError("grant_denied", "Revoke the current duty first.", 409)
            if user.role == "customer" and _has_customer_activity(session, subject_id):
                raise ApplicationError("grant_denied", "Operations grant unavailable.", 409)
            user.role = "operations"
            action = "granted"
            recorded_duty = duty
            if grant is None:
                session.add(OperationsGrant(user_id=subject_id, duty=duty))
            else:
                grant.duty = duty
                grant.granted_at = datetime.now(UTC)
                grant.revoked_at = None

        session.execute(
            update(AuthSession)
            .where(AuthSession.user_id == subject_id, AuthSession.revoked_at.is_(None))
            .values(revoked_at=datetime.now(UTC))
        )
        session.add(OperationsGrantAudit(subject_id=subject_id, action=action, duty=recorded_duty))
        session.add(
            OutboxEvent(
                event_type=f"security.operations_{action}",
                aggregate_type="user",
                aggregate_id=subject_id,
                topic="credify.security.events",
                payload={"duty": recorded_duty, "actor_type": "local_operator"},
            )
        )
    return True


def _has_customer_activity(session: Session, user_id: UUID) -> bool:
    checks = (
        select(CoreCustomerMapping.user_id).where(CoreCustomerMapping.user_id == user_id),
        select(CoreOnboarding.user_id).where(CoreOnboarding.user_id == user_id),
        select(TransferWorkflow.id).where(
            or_(
                TransferWorkflow.sender_user_id == user_id,
                TransferWorkflow.recipient_user_id == user_id,
            )
        ),
        select(Beneficiary.id).where(
            or_(Beneficiary.owner_user_id == user_id, Beneficiary.recipient_user_id == user_id)
        ),
        select(KycSubmission.id).where(KycSubmission.user_id == user_id),
    )
    return any(session.scalar(query.limit(1)) is not None for query in checks)


def list_operations_cases(
    session: Session, authenticated: AuthenticatedUser, *, limit: int
) -> list[UnknownTransferCase]:
    with session.begin():
        actor = lock_authorized_actor(session, authenticated, recent_minutes=15)
        if actor.role != "operations":
            raise ApplicationError("forbidden", "Operations access required.", 403)
        grant = session.scalar(
            select(OperationsGrant)
            .where(
                OperationsGrant.user_id == actor.id,
                OperationsGrant.revoked_at.is_(None),
            )
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if grant is None:
            raise ApplicationError("forbidden", "Operations access required.", 403)
        cases = list_unknown_transfer_cases(session, limit=limit)
        session.add(OperationsAccessAudit(actor_id=actor.id, action="case_list"))
        return cases
