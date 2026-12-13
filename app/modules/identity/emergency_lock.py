from datetime import UTC, datetime

from sqlalchemy import update
from sqlalchemy.orm import Session

from app.core.errors import ApplicationError
from app.modules.identity.authorization import lock_authorized_actor
from app.modules.identity.models import AuthSession
from app.modules.identity.passwords import PasswordSecurity
from app.modules.identity.service import AuthenticatedUser, identity_event


def activate_emergency_lock(
    session: Session,
    authenticated: AuthenticatedUser,
    password: str,
    passwords: PasswordSecurity,
) -> None:
    """Restrict a customer and revoke every session in the same durable commit."""
    with session.begin():
        actor = lock_authorized_actor(session, authenticated)
        if actor.role != "customer":
            raise ApplicationError("forbidden", "Customer access is required.", 403)
        if not passwords.verify(password, actor.password_hash):
            raise ApplicationError("invalid_credentials", "Invalid credentials.", 401)
        now = datetime.now(UTC)
        actor.is_locked = True
        session.execute(
            update(AuthSession)
            .where(AuthSession.user_id == actor.id, AuthSession.revoked_at.is_(None))
            .values(revoked_at=now)
        )
        identity_event(session, actor.id, "identity.emergency_lock_activated", {})
