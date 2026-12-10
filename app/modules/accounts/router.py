from typing import Annotated

from fastapi import APIRouter, Depends

from app.integrations.fineract.adapter import CoreBankingAdapter
from app.modules.accounts.dependencies import get_core_adapter
from app.modules.accounts.schemas import WalletResponse
from app.modules.accounts.views import get_primary_wallet
from app.modules.identity.router import CurrentUser, DatabaseSession

router = APIRouter(prefix="/accounts", tags=["Accounts"])
CoreAdapter = Annotated[CoreBankingAdapter, Depends(get_core_adapter)]


@router.get("/me", response_model=WalletResponse)
def my_primary_wallet(
    authenticated: CurrentUser,
    session: DatabaseSession,
    adapter: CoreAdapter,
) -> WalletResponse:
    return get_primary_wallet(session, authenticated.user.id, adapter)
