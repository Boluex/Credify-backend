from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import ApplicationError
from app.core.tier_policy import DemoTierPolicy
from app.database.models import OutboxEvent
from app.modules.accounts.models import CoreAccountMapping, CoreOnboarding
from app.modules.beneficiaries.models import Beneficiary
from app.modules.identity.authorization import lock_authorized_actor
from app.modules.identity.models import User
from app.modules.identity.service import AuthenticatedUser
from app.modules.tiers.eligibility import current_rule


def list_beneficiaries(session: Session, owner_id: UUID, limit: int) -> list[Beneficiary]:
    return list(
        session.scalars(
            select(Beneficiary)
            .where(Beneficiary.owner_user_id == owner_id)
            .order_by(Beneficiary.created_at, Beneficiary.id)
            .limit(limit)
        )
    )


def add_beneficiary(
    session: Session,
    authenticated: AuthenticatedUser,
    recipient_id: UUID,
    policy: DemoTierPolicy,
) -> tuple[Beneficiary, bool]:
    if not policy.enabled:
        raise ApplicationError(
            "beneficiaries_unavailable", "Beneficiaries are unavailable for this demo.", 503
        )

    with session.begin():
        try:
            owner = lock_authorized_actor(session, authenticated, subject_id=recipient_id)
        except ApplicationError as error:
            if error.code == "not_found":
                raise _recipient_unavailable() from None
            raise
        if current_rule(session, owner, policy) is None:
            raise ApplicationError("tier_ineligible", "Current demo requirements are unmet.", 403)
        if owner.role != "customer":
            raise ApplicationError("forbidden", "Customer access is required.", 403)
        owner_mapping = _ready_primary_mapping(session, owner.id)
        if owner_mapping is None:
            raise ApplicationError("account_not_ready", "Primary account is not ready.", 409)

        recipient_owner = session.get(User, recipient_id, populate_existing=True)
        if recipient_owner is None:
            raise _recipient_unavailable()
        if recipient_id == owner.id or recipient_owner.role != "customer":
            raise _recipient_unavailable()
        if not recipient_owner.is_active or recipient_owner.is_locked:
            raise _recipient_unavailable()
        if current_rule(session, recipient_owner, policy) is None:
            raise _recipient_unavailable()
        if _ready_primary_mapping(session, recipient_owner.id) is None:
            raise _recipient_unavailable()

        existing = session.scalar(
            select(Beneficiary).where(
                Beneficiary.owner_user_id == owner.id,
                Beneficiary.recipient_user_id == recipient_owner.id,
            )
        )
        if existing is not None:
            return existing, False

        row = Beneficiary(owner_user_id=owner.id, recipient_user_id=recipient_owner.id)
        session.add(row)
        session.flush()
        session.add(
            OutboxEvent(
                event_type="account.beneficiary_added",
                aggregate_type="user",
                aggregate_id=owner.id,
                topic="credify.account.events",
                payload={"beneficiary_id": str(row.id)},
            )
        )
        return row, True


def remove_beneficiary(
    session: Session, authenticated: AuthenticatedUser, beneficiary_id: UUID
) -> None:
    with session.begin():
        owner = lock_authorized_actor(session, authenticated)
        row = session.scalar(
            select(Beneficiary)
            .where(
                Beneficiary.id == beneficiary_id,
                Beneficiary.owner_user_id == owner.id,
            )
            .with_for_update()
        )
        if row is None:
            raise ApplicationError("beneficiary_not_found", "Beneficiary not found.", 404)
        session.delete(row)
        session.add(
            OutboxEvent(
                event_type="account.beneficiary_removed",
                aggregate_type="user",
                aggregate_id=owner.id,
                topic="credify.account.events",
                payload={"beneficiary_id": str(beneficiary_id)},
            )
        )


def _ready_primary_mapping(session: Session, user_id: UUID) -> CoreAccountMapping | None:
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


def _recipient_unavailable() -> ApplicationError:
    return ApplicationError("beneficiary_unavailable", "This recipient is unavailable.", 404)
