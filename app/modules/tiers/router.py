from fastapi import APIRouter, Request

from app.modules.identity.router import CurrentUser, DatabaseSession
from app.modules.tiers.service import TierStatus, get_tier_status

router = APIRouter(tags=["Demo tiers"])


@router.get("/me/limits", response_model=TierStatus)
def limits(authenticated: CurrentUser, session: DatabaseSession, request: Request) -> TierStatus:
    return get_tier_status(session, authenticated, request.app.state.settings.demo_tier_policy)
