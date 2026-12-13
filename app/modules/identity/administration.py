from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.core.errors import ApplicationError
from app.database.models import OutboxEvent
from app.modules.identity.models import AuthSession, SecurityAudit, User


def change_demo_admin_role(session: Session, subject_id: UUID, *, grant: bool) -> bool:
    """Operator-only helper, deliberately not exposed as a customer API."""
    with session.begin():
        user = session.scalar(
            select(User)
            .where(User.id == subject_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if user is None:
            raise ApplicationError("not_found", "Customer not found.", 404)
        if user.role == "operations":
            raise ApplicationError("role_change_denied", "Role change unavailable.", 409)
        role = "admin" if grant else "customer"
        if user.role == role:
            return False
        before = user.role
        user.role = role
        session.execute(
            update(AuthSession)
            .where(
                AuthSession.user_id == subject_id,
                AuthSession.revoked_at.is_(None),
            )
            .values(revoked_at=datetime.now(UTC))
        )
        action = "admin_role_granted" if grant else "admin_role_revoked"
        session.add(
            SecurityAudit(subject_id=subject_id, action=action, before_role=before, after_role=role)
        )
        session.add(
            OutboxEvent(
                event_type=f"security.{action}",
                aggregate_type="user",
                aggregate_id=subject_id,
                topic="credify.security.events",
                payload={"role": role, "actor_type": "local_operator"},
            )
        )
    return True
