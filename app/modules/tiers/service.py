from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.core.tier_policy import DemoTierPolicy, business_day
from app.modules.identity.authorization import lock_authorized_actor
from app.modules.identity.schemas import UserResponse
from app.modules.identity.service import AuthenticatedUser
from app.modules.tiers.eligibility import current_rule
from app.modules.tiers.reservations import used_capacity


class TierStatus(BaseModel):
    scope: Literal["SYNTHETIC_DEMO"] = "SYNTHETIC_DEMO"
    officially_verified: Literal[False] = False
    transfers_available: Literal[False] = False
    policy_enabled: bool
    policy_version: str
    policy_digest: str
    tier: int
    currency: Literal["NGN"] = "NGN"
    timezone: Literal["Africa/Lagos"] = "Africa/Lagos"
    day: date
    per_transfer_ngn: Decimal | None
    daily_ngn: Decimal | None
    used_ngn: Decimal
    remaining_ngn: Decimal


def get_tier_status(
    session: Session, authenticated: AuthenticatedUser, policy: DemoTierPolicy
) -> TierStatus:
    with session.begin():
        user = lock_authorized_actor(session, authenticated)
        rule = current_rule(session, user, policy)
        day = business_day(datetime.now(UTC))
        used = used_capacity(session, user.id, day)
        return TierStatus(
            policy_enabled=policy.enabled,
            policy_version=policy.version,
            policy_digest=policy.digest,
            tier=user.tier,
            day=day,
            per_transfer_ngn=rule.per_transfer_ngn if rule else None,
            daily_ngn=rule.daily_ngn if rule else None,
            used_ngn=used,
            remaining_ngn=max(Decimal("0.00"), rule.daily_ngn - used) if rule else Decimal("0.00"),
        )


def get_profile(
    session: Session, authenticated: AuthenticatedUser, policy: DemoTierPolicy
) -> UserResponse:
    with session.begin():
        user = lock_authorized_actor(session, authenticated)
        current_rule(session, user, policy)
        return UserResponse.model_validate(user)
