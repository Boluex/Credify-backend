from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.tier_policy import DemoTierPolicy, TierRule
from app.database.models import OutboxEvent
from app.modules.identity.models import User
from app.modules.kyc.models import KycSubmission
from app.modules.tiers.models import TierAssignmentAudit


def current_rule(session: Session, user: User, policy: DemoTierPolicy) -> TierRule | None:
    """Caller holds the User lock; KYC rows are locked before evaluating expiry."""
    rule = None
    if policy.enabled and user.is_active and not user.is_locked:
        rows = list(
            session.scalars(
                select(KycSubmission)
                .where(KycSubmission.user_id == user.id)
                .order_by(KycSubmission.id)
                .with_for_update()
                .execution_options(populate_existing=True)
            )
        )
        now = datetime.now(UTC)
        approved = {
            row.kind
            for row in rows
            if row.status == "APPROVED_BY_ADMIN_FOR_DEMO"
            and row.encrypted_payload is not None
            and row.purged_at is None
            and row.expires_at > now
        }
        for candidate in policy.rules:
            if set(candidate.approved_kinds).issubset(approved) and (
                not candidate.require_contact_verified or user.contact_verified
            ):
                rule = candidate
    tier = rule.tier if rule else 0
    if user.tier != tier:
        before = user.tier
        user.tier = tier
        session.add(
            TierAssignmentAudit(
                user_id=user.id, before_tier=before, after_tier=tier, policy_digest=policy.digest
            )
        )
        session.add(
            OutboxEvent(
                event_type="account.demo_tier_changed",
                aggregate_type="user",
                aggregate_id=user.id,
                topic="credify.account.events",
                payload={"before_tier": before, "tier": tier, "policy_digest": policy.digest},
            )
        )
    return rule
