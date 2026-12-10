from datetime import UTC, date, datetime
from decimal import Decimal
from uuid import UUID

from sqlalchemy import func, or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.core.errors import ApplicationError
from app.core.tier_policy import DemoTierPolicy, TierRule, business_day, ngn_amount
from app.database.models import OutboxEvent
from app.modules.identity.models import User
from app.modules.tiers.eligibility import current_rule
from app.modules.tiers.models import LimitReservation


def lock_limit_user(session: Session, user_id: UUID) -> User:
    """Internal primitive: caller owns the transaction and workflow authorization."""
    if not session.in_transaction():
        raise RuntimeError("Limit operations require an explicit caller transaction")
    user = session.scalar(
        select(User)
        .where(User.id == user_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if user is None:
        raise ApplicationError("not_found", "Customer not found.", 404)
    return user


def used_capacity(session: Session, user_id: UUID, day: date) -> Decimal:
    value = session.scalar(
        select(func.coalesce(func.sum(LimitReservation.amount), 0)).where(
            LimitReservation.user_id == user_id,
            LimitReservation.state != "RELEASED",
            or_(
                LimitReservation.reserved_on == day,
                LimitReservation.state.in_(("RESERVED", "UNKNOWN")),
                LimitReservation.resolved_on == day,
            ),
        )
    )
    return Decimal(value).quantize(Decimal("0.01"))


def require_rule(session: Session, user: User, policy: DemoTierPolicy) -> TierRule:
    rule = current_rule(session, user, policy)
    if not policy.enabled:
        raise ApplicationError("demo_limits_disabled", "Demo limit policy is disabled.", 503)
    if rule is None:
        raise ApplicationError("tier_ineligible", "Current demo tier requirements are unmet.", 403)
    return rule


def check_caps(rule: TierRule, amount: Decimal, total: Decimal) -> None:
    if amount > rule.per_transfer_ngn:
        raise ApplicationError("transfer_limit_exceeded", "Per-transfer demo cap exceeded.", 409)
    if total > rule.daily_ngn:
        raise ApplicationError("daily_limit_exceeded", "Daily demo capacity is insufficient.", 409)


def reservation_event(session: Session, row: LimitReservation) -> None:
    session.add(
        OutboxEvent(
            event_type=f"account.limit_{row.state.lower()}",
            aggregate_type="user",
            aggregate_id=row.user_id,
            topic="credify.account.events",
            payload={"workflow_id": str(row.workflow_id), "state": row.state},
        )
    )


def reserve_capacity(
    session: Session,
    user_id: UUID,
    workflow_id: UUID,
    amount: Decimal | str,
    currency: str,
    policy: DemoTierPolicy,
) -> LimitReservation:
    user = lock_limit_user(session, user_id)
    try:
        value = ngn_amount(amount)
    except ValueError:
        raise ApplicationError(
            "invalid_amount", "Use a positive two-decimal NGN amount.", 422
        ) from None
    if currency != "NGN":
        raise ApplicationError("unsupported_currency", "Only demo NGN is supported.", 422)
    existing = session.get(LimitReservation, workflow_id, populate_existing=True)
    if existing is not None:
        if (existing.user_id, existing.amount, existing.currency) != (user_id, value, currency):
            raise ApplicationError("reservation_conflict", "Workflow reservation conflicts.", 409)
        return existing
    rule = require_rule(session, user, policy)
    day = business_day(datetime.now(UTC))
    check_caps(rule, value, used_capacity(session, user_id, day) + value)
    created = session.scalar(
        insert(LimitReservation)
        .values(
            workflow_id=workflow_id,
            user_id=user_id,
            amount=value,
            currency=currency,
            tier=rule.tier,
            policy_digest=policy.digest,
            reserved_on=day,
            state="RESERVED",
        )
        .on_conflict_do_nothing(index_elements=[LimitReservation.workflow_id])
        .returning(LimitReservation)
    )
    if created is None:
        raise ApplicationError("reservation_conflict", "Workflow reservation conflicts.", 409)
    reservation_event(session, created)
    return created


def locked_reservation(session: Session, user_id: UUID, workflow_id: UUID) -> LimitReservation:
    row = session.scalar(
        select(LimitReservation)
        .where(LimitReservation.workflow_id == workflow_id, LimitReservation.user_id == user_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if row is None:
        raise ApplicationError("not_found", "Reservation not found.", 404)
    return row


def begin_dispatch(
    session: Session, user_id: UUID, workflow_id: UUID, policy: DemoTierPolicy
) -> LimitReservation:
    """Reauthorize, then persist UNKNOWN before a future single core submission."""
    user = lock_limit_user(session, user_id)
    row = locked_reservation(session, user_id, workflow_id)
    if row.state != "RESERVED":
        raise ApplicationError("reservation_state_conflict", "Workflow cannot be dispatched.", 409)
    rule = require_rule(session, user, policy)
    # The RESERVED row is already included in used_capacity; adding its amount
    # again would count this workflow twice at the dispatch boundary.
    check_caps(rule, row.amount, used_capacity(session, user_id, business_day(datetime.now(UTC))))
    row.tier = rule.tier
    row.policy_digest = policy.digest
    row.state = "UNKNOWN"
    row.updated_at = datetime.now(UTC)
    reservation_event(session, row)
    return row


def commit_capacity(session: Session, user_id: UUID, workflow_id: UUID) -> LimitReservation:
    """Internal reconciliation only: future caller must prove the exact core success."""
    lock_limit_user(session, user_id)
    row = locked_reservation(session, user_id, workflow_id)
    if row.state == "COMMITTED":
        return row
    if row.state != "UNKNOWN":
        raise ApplicationError("reservation_state_conflict", "Workflow cannot be committed.", 409)
    row.state = "COMMITTED"
    row.updated_at = datetime.now(UTC)
    row.resolved_on = business_day(row.updated_at)
    reservation_event(session, row)
    return row


def release_capacity(session: Session, user_id: UUID, workflow_id: UUID) -> LimitReservation:
    """Cancel only a pre-dispatch reservation. UNKNOWN has no normal release path."""
    lock_limit_user(session, user_id)
    row = locked_reservation(session, user_id, workflow_id)
    if row.state == "RELEASED":
        return row
    if row.state != "RESERVED":
        raise ApplicationError("reservation_state_conflict", "Workflow cannot be released.", 409)
    return _release(row, session)


def reject_capacity(session: Session, user_id: UUID, workflow_id: UUID) -> LimitReservation:
    """Release UNKNOWN only when the transfer adapter classified a definite rejection."""
    lock_limit_user(session, user_id)
    row = locked_reservation(session, user_id, workflow_id)
    if row.state == "RELEASED":
        return row
    if row.state != "UNKNOWN":
        raise ApplicationError("reservation_state_conflict", "Workflow cannot be released.", 409)
    return _release(row, session)


def _release(row: LimitReservation, session: Session) -> LimitReservation:
    row.state = "RELEASED"
    row.updated_at = datetime.now(UTC)
    row.resolved_on = business_day(row.updated_at)
    reservation_event(session, row)
    return row
