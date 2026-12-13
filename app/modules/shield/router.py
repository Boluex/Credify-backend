from fastapi import APIRouter, Request

from app.modules.identity.router import CurrentUser, DatabaseSession, check_attempt
from app.modules.shield.schemas import ShieldSettingsResponse, ShieldSettingsUpdate
from app.modules.shield.service import get_settings, update_settings

router = APIRouter(prefix="/me/shield", tags=["Shield"])


@router.get("", response_model=ShieldSettingsResponse)
def shield_get(authenticated: CurrentUser, session: DatabaseSession) -> ShieldSettingsResponse:
    return get_settings(session, authenticated.user.id)


@router.put("", response_model=ShieldSettingsResponse)
def shield_put(
    data: ShieldSettingsUpdate,
    request: Request,
    authenticated: CurrentUser,
    session: DatabaseSession,
) -> ShieldSettingsResponse:
    check_attempt(request, "shield_settings", authenticated.user.contact)
    return update_settings(session, authenticated, data, request.app.state.passwords)
