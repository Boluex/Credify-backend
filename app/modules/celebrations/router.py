from datetime import datetime
from zoneinfo import ZoneInfo

from fastapi import APIRouter

from app.modules.celebrations import service
from app.modules.celebrations.calendar import UpcomingCelebration, upcoming_celebrations
from app.modules.celebrations.schemas import CelebrationResponse, CelebrationUpdate
from app.modules.identity.router import CurrentUser, DatabaseSession

router = APIRouter(prefix="/me/celebrations", tags=["Celebrations"])


@router.get("", response_model=CelebrationResponse)
def get_preferences(authenticated: CurrentUser, session: DatabaseSession) -> CelebrationResponse:
    return service.get_preferences(session, authenticated)


@router.put("", response_model=CelebrationResponse)
def update_preferences(
    data: CelebrationUpdate, authenticated: CurrentUser, session: DatabaseSession
) -> CelebrationResponse:
    return service.update_preferences(session, authenticated, data)


@router.get("/upcoming", response_model=list[UpcomingCelebration])
def upcoming(authenticated: CurrentUser, session: DatabaseSession) -> list[UpcomingCelebration]:
    preferences = service.get_preferences(session, authenticated)
    return upcoming_celebrations(
        preferences.events,
        preferences.birthday_month,
        preferences.birthday_day,
        datetime.now(ZoneInfo("Africa/Lagos")).date(),
    )
