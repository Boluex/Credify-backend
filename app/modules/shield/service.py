from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import ApplicationError
from app.database.models import OutboxEvent
from app.modules.identity.authorization import lock_authorized_actor
from app.modules.identity.passwords import PasswordSecurity
from app.modules.identity.service import AuthenticatedUser
from app.modules.shield.models import ShieldSettings
from app.modules.shield.schemas import ShieldSettingsResponse, ShieldSettingsUpdate

CONTROL_FIELDS = (
    "night_guard_enabled",
    "large_transaction_enabled",
    "double_check_enabled",
    "location_guard_enabled",
    "scam_alert_enabled",
    "adaptive_enabled",
)


def get_settings(session: Session, owner_id: UUID) -> ShieldSettingsResponse:
    with session.begin():
        row = session.get(ShieldSettings, owner_id)
        return (
            ShieldSettingsResponse.model_validate(row)
            if row
            else ShieldSettingsResponse(**dict.fromkeys(CONTROL_FIELDS, False))
        )


def update_settings(
    session: Session,
    authenticated: AuthenticatedUser,
    request: ShieldSettingsUpdate,
    passwords: PasswordSecurity,
) -> ShieldSettingsResponse:
    with session.begin():
        owner = lock_authorized_actor(session, authenticated)
        if owner.role != "customer":
            raise ApplicationError("forbidden", "Customer access is required.", 403)
        if not passwords.verify(request.password.get_secret_value(), owner.password_hash):
            raise ApplicationError("invalid_credentials", "Invalid credentials.", 401)
        row = session.scalar(
            select(ShieldSettings)
            .where(ShieldSettings.user_id == owner.id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if row is None:
            row = ShieldSettings(user_id=owner.id, revision=1)
            session.add(row)
        else:
            row.revision += 1
        for field in CONTROL_FIELDS:
            setattr(row, field, getattr(request, field))
        row.night_start_local = request.night_start_local
        row.night_end_local = request.night_end_local
        row.large_threshold_ngn = request.large_threshold_ngn
        row.updated_at = datetime.now(UTC)
        session.add(
            OutboxEvent(
                event_type="security.shield_settings_changed",
                aggregate_type="user",
                aggregate_id=owner.id,
                topic="credify.security.events",
                payload={"enabled_controls": [f for f in CONTROL_FIELDS if getattr(row, f)]},
            )
        )
        session.flush()
        return ShieldSettingsResponse.model_validate(row)


def require_supported_controls(session: Session, owner_id: UUID) -> None:
    """No active Shield control may silently bypass its missing verifier."""
    settings = session.get(ShieldSettings, owner_id, populate_existing=True)
    if settings is not None and any(getattr(settings, name) for name in CONTROL_FIELDS):
        raise ApplicationError(
            "shield_verification_unavailable",
            "An enabled security control cannot be verified yet.",
            503,
        )
