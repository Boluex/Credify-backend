from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import ApplicationError
from app.database.models import OutboxEvent
from app.modules.identity.models import AuthSession, Device, User
from app.modules.identity.schemas import DeviceRequest


def device_event(session: Session, user_id: UUID, device_id: UUID, event_type: str) -> None:
    session.add(
        OutboxEvent(
            event_type=event_type,
            aggregate_type="user",
            aggregate_id=user_id,
            topic="credify.device.events",
            payload={"device_id": str(device_id)},
        )
    )


def register_device(session: Session, user_id: UUID, data: DeviceRequest) -> Device:
    with session.begin():
        user = session.scalar(
            select(User)
            .where(User.id == user_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if user is None or not user.is_active or user.is_locked:
            raise ApplicationError("unauthenticated", "Authentication required.", 401)
        device = Device(user_id=user_id, label=data.label, platform=data.platform)
        session.add(device)
        session.flush()
        device_event(session, user_id, device.id, "device.registered")
    return device


def list_devices(session: Session, user_id: UUID, limit: int) -> list[Device]:
    with session.begin():
        return list(
            session.scalars(
                select(Device)
                .where(Device.user_id == user_id)
                .order_by(Device.created_at.desc())
                .limit(limit)
            )
        )


def revoke_device(session: Session, user_id: UUID, device_id: UUID) -> None:
    with session.begin():
        session.scalar(select(User).where(User.id == user_id).with_for_update())
        device = session.scalar(
            select(Device)
            .where(
                Device.id == device_id,
                Device.user_id == user_id,
            )
            .with_for_update()
        )
        if device is None:
            raise ApplicationError("not_found", "Device not found.", 404)
        if device.revoked_at is None:
            now = datetime.now(UTC)
            device.revoked_at = now
            device.is_trusted = False
            families = session.scalars(
                select(AuthSession)
                .where(
                    AuthSession.device_id == device_id,
                    AuthSession.user_id == user_id,
                    AuthSession.revoked_at.is_(None),
                )
                .with_for_update()
            )
            for family in families:
                family.revoked_at = now
            device_event(session, user_id, device_id, "device.revoked")
