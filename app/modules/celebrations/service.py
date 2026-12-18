from datetime import date
from uuid import UUID

from sqlalchemy.orm import Session

from app.modules.celebrations.models import CelebrationPreferences
from app.modules.celebrations.schemas import (
    CelebrationEvents,
    CelebrationResponse,
    CelebrationUpdate,
)
from app.modules.identity.authorization import lock_authorized_actor
from app.modules.identity.service import AuthenticatedUser


def _response(row: CelebrationPreferences | None) -> CelebrationResponse:
    return CelebrationResponse(
        events=CelebrationEvents.model_validate(row.events) if row else CelebrationEvents(),
        onboarding_completed=row.onboarding_completed if row else False,
        birthday_month=row.birthday_month if row else None,
        birthday_day=row.birthday_day if row else None,
        birthday_source=row.birthday_source if row else None,
    )


def get_preferences(session: Session, authenticated: AuthenticatedUser) -> CelebrationResponse:
    with session.begin():
        actor = lock_authorized_actor(session, authenticated)
        return _response(session.get(CelebrationPreferences, actor.id))


def update_preferences(
    session: Session, authenticated: AuthenticatedUser, data: CelebrationUpdate
) -> CelebrationResponse:
    with session.begin():
        actor = lock_authorized_actor(session, authenticated)
        row = session.get(CelebrationPreferences, actor.id)
        if row is None:
            row = CelebrationPreferences(owner_id=actor.id, events={})
            session.add(row)
        row.events = data.events.model_dump()
        row.onboarding_completed = data.onboarding_completed
        if {"birthday_month", "birthday_day"} <= data.model_fields_set:
            row.birthday_month = data.birthday_month
            row.birthday_day = data.birthday_day
            row.birthday_source = "manual" if data.birthday_month is not None else None
        session.flush()
        return _response(row)


def set_birthday_from_kyc(session: Session, owner_id: UUID, birth_date: date) -> None:
    """Called inside the KYC submission transaction after locking the owner."""
    row = session.get(CelebrationPreferences, owner_id)
    if row is None:
        row = CelebrationPreferences(owner_id=owner_id, events=CelebrationEvents().model_dump())
        session.add(row)
    if row.birthday_source != "manual":
        row.birthday_month = birth_date.month
        row.birthday_day = birth_date.day
        row.birthday_source = "kyc"


def clear_birthday_from_kyc(session: Session, owner_id: UUID) -> None:
    row = session.get(CelebrationPreferences, owner_id)
    if row is not None and row.birthday_source == "kyc":
        row.birthday_month = None
        row.birthday_day = None
        row.birthday_source = None
