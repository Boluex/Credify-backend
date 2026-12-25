from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Query, Request

from app.integrations.fineract.adapter import CoreBankingAdapter
from app.modules.accounts.dependencies import get_core_adapter, get_sandbox_core_adapter
from app.modules.accounts.sandbox import (
    demo_fund_wallet,
    list_beneficiaries_directory,
    list_unified_activity,
    lookup_recipient_account,
    provision_primary_wallet,
)
from app.modules.accounts.schemas import (
    AccountLookupResponse,
    ActivityFeedResponse,
    DemoFundRequest,
    DemoFundResponse,
    SavedBeneficiaryDirectoryItem,
    WalletResponse,
)
from app.modules.accounts.views import get_primary_wallet
from app.modules.identity.router import CurrentUser, DatabaseSession

router = APIRouter(tags=["Accounts"])
CoreAdapter = Annotated[CoreBankingAdapter, Depends(get_core_adapter)]
SandboxCoreAdapter = Annotated[CoreBankingAdapter, Depends(get_sandbox_core_adapter)]


@router.get("/accounts/me", response_model=WalletResponse, response_model_exclude_none=True)
def my_primary_wallet(
    authenticated: CurrentUser,
    session: DatabaseSession,
    adapter: CoreAdapter,
) -> WalletResponse:
    return get_primary_wallet(session, authenticated.user.id, adapter)


@router.post(
    "/accounts/me/provision",
    response_model=WalletResponse,
    response_model_exclude_none=True,
    status_code=201,
)
def provision_wallet(
    authenticated: CurrentUser,
    session: DatabaseSession,
    request: Request,
    adapter: SandboxCoreAdapter,
) -> WalletResponse:
    return provision_primary_wallet(session, authenticated, adapter, request.app.state.settings)


@router.post("/accounts/me/demo-fund", response_model=DemoFundResponse, status_code=201)
def fund_wallet_demo(
    data: DemoFundRequest,
    authenticated: CurrentUser,
    session: DatabaseSession,
    request: Request,
    adapter: SandboxCoreAdapter,
    idempotency_key: Annotated[UUID, Header(alias="Idempotency-Key")],
) -> DemoFundResponse:
    return demo_fund_wallet(
        session,
        authenticated,
        data.amount,
        idempotency_key,
        adapter,
        request.app.state.settings,
    )


@router.get("/accounts/lookup", response_model=AccountLookupResponse)
def lookup_account(
    authenticated: CurrentUser,
    session: DatabaseSession,
    request: Request,
    query: Annotated[str, Query(min_length=3, max_length=120)],
) -> AccountLookupResponse:
    return lookup_recipient_account(session, authenticated, query, request.app.state.settings)


@router.get("/accounts/beneficiaries", response_model=list[SavedBeneficiaryDirectoryItem])
def beneficiaries_directory(
    authenticated: CurrentUser,
    session: DatabaseSession,
    request: Request,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
) -> list[SavedBeneficiaryDirectoryItem]:
    return list_beneficiaries_directory(
        session, authenticated.user.id, request.app.state.settings, limit=limit
    )


@router.get("/activity", response_model=ActivityFeedResponse)
def unified_activity(
    authenticated: CurrentUser,
    session: DatabaseSession,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
) -> ActivityFeedResponse:
    return list_unified_activity(session, authenticated.user.id, limit=limit)
