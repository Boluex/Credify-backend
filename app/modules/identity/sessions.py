import hashlib
import re
import secrets
from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import ApplicationError
from app.core.tier_policy import DemoTierPolicy
from app.database.models import OutboxEvent
from app.modules.identity.models import AuthSession, Device, RefreshCredential, User
from app.modules.identity.schemas import LoginResponse, UserResponse
from app.modules.identity.service import identity_event
from app.modules.tiers.eligibility import current_rule


def refresh_session(
    session: Session, token: str, access_minutes: int, policy: DemoTierPolicy | None = None
) -> LoginResponse:
    error = ApplicationError("invalid_session", "Session could not be refreshed.", 401)
    if not re.fullmatch(r"cr_[a-zA-Z0-9_-]{43}", token):
        raise error
    digest = hashlib.sha256(token.encode()).hexdigest()
    result = None
    with session.begin():
        identifiers = session.execute(
            select(RefreshCredential.session_id, AuthSession.user_id)
            .join(AuthSession, RefreshCredential.session_id == AuthSession.id)
            .where(RefreshCredential.token_hash == digest)
        ).first()
        if identifiers is not None:
            # All session mutations lock user before session so refresh and
            # revocation serialize without a conflicting lock order.
            user = session.scalar(
                select(User)
                .where(User.id == identifiers.user_id)
                .with_for_update()
                .execution_options(populate_existing=True)
            )
            family = session.scalar(
                select(AuthSession)
                .where(
                    AuthSession.id == identifiers.session_id,
                )
                .with_for_update()
            )
            credential = session.scalar(
                select(RefreshCredential)
                .where(
                    RefreshCredential.token_hash == digest,
                )
                .with_for_update()
            )
            if user is None or family is None or credential is None:
                raise error
            now = datetime.now(UTC)
            if credential.consumed_at is not None:
                if family.revoked_at is None:
                    family.revoked_at = now
                    session.add(
                        OutboxEvent(
                            event_type="security.refresh_reuse",
                            aggregate_type="user",
                            aggregate_id=user.id,
                            topic="credify.security.events",
                            payload={"session_id": str(family.id), "reason": "refresh_reuse"},
                        )
                    )
            elif (
                family.revoked_at is None
                and family.refresh_expires_at is not None
                and family.refresh_expires_at > now
                and user.is_active
                and not user.is_locked
                and device_is_eligible(session, family, user.id)
            ):
                current_rule(session, user, policy or DemoTierPolicy())
                credential.consumed_at = now
                session.flush()  # Release the partial unique current-token slot first.
                access_token = "ca_" + secrets.token_urlsafe(32)
                refresh_token = "cr_" + secrets.token_urlsafe(32)
                family.token_hash = hashlib.sha256(access_token.encode()).hexdigest()
                family.expires_at = min(
                    now + timedelta(minutes=access_minutes), family.refresh_expires_at
                )
                session.add(
                    RefreshCredential(
                        token_hash=hashlib.sha256(refresh_token.encode()).hexdigest(),
                        session_id=family.id,
                    )
                )
                identity_event(
                    session, user.id, "identity.session_refreshed", {"session_id": str(family.id)}
                )
                result = LoginResponse(
                    access_token=access_token,
                    refresh_token=refresh_token,
                    session_id=family.id,
                    expires_in=max(0, int((family.expires_at - now).total_seconds())),
                    refresh_expires_in=max(
                        0, int((family.refresh_expires_at - now).total_seconds())
                    ),
                    user=UserResponse.model_validate(user),
                )
    # Reuse revocation must commit before returning an error, not roll back.
    if result is None:
        raise error
    return result


def device_is_eligible(session: Session, family: AuthSession, user_id: UUID) -> bool:
    if family.device_id is None:
        return True
    return (
        session.scalar(
            select(Device.id).where(
                Device.id == family.device_id,
                Device.user_id == user_id,
                Device.revoked_at.is_(None),
            )
        )
        is not None
    )


def list_sessions(session: Session, user_id: UUID, limit: int) -> list[AuthSession]:
    with session.begin():
        return list(
            session.scalars(
                select(AuthSession)
                .where(AuthSession.user_id == user_id)
                .order_by(AuthSession.created_at.desc())
                .limit(limit)
            )
        )


def revoke_session(session: Session, user_id: UUID, session_id: UUID) -> None:
    with session.begin():
        session.scalar(select(User).where(User.id == user_id).with_for_update())
        family = session.scalar(
            select(AuthSession)
            .where(
                AuthSession.id == session_id,
                AuthSession.user_id == user_id,
            )
            .with_for_update()
        )
        if family is None:
            raise ApplicationError("not_found", "Session not found.", 404)
        if family.revoked_at is None:
            family.revoked_at = datetime.now(UTC)
            identity_event(
                session, user_id, "identity.session_ended", {"session_id": str(family.id)}
            )
