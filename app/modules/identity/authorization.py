from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import ApplicationError
from app.modules.identity.models import AuthSession, User
from app.modules.identity.service import AuthenticatedUser
from app.modules.identity.sessions import device_is_eligible


def lock_authorized_actor(
    session: Session,
    authenticated: AuthenticatedUser,
    *,
    subject_id: UUID | None = None,
    require_admin: bool = False,
    recent_minutes: int | None = None,
) -> User:
    """Inside a transaction: lock users in UUID order, then recheck the session."""
    identifiers = {authenticated.user.id}
    if subject_id is not None:
        identifiers.add(subject_id)
    principals = {
        user.id: user
        for user in session.scalars(
            select(User)
            .where(User.id.in_(identifiers))
            .order_by(User.id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    }
    actor = principals.get(authenticated.user.id)
    if actor is None or not actor.is_active or actor.is_locked:
        raise ApplicationError("unauthenticated", "Authentication required.", 401)
    credential = session.scalar(
        select(AuthSession)
        .where(
            AuthSession.id == authenticated.session_id,
            AuthSession.user_id == actor.id,
        )
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    now = datetime.now(UTC)
    if (
        credential is None
        or credential.revoked_at is not None
        or credential.expires_at <= now
        or not device_is_eligible(session, credential, actor.id)
    ):
        raise ApplicationError("unauthenticated", "Authentication required.", 401)
    if require_admin and actor.role != "admin":
        raise ApplicationError("forbidden", "Administrator access required.", 403)
    if recent_minutes is not None and credential.created_at <= now - timedelta(
        minutes=recent_minutes
    ):
        raise ApplicationError(
            "fresh_login_required", "Sign in again before this review action.", 403
        )
    if subject_id is not None and subject_id not in principals:
        raise ApplicationError("not_found", "Customer not found.", 404)
    return actor
