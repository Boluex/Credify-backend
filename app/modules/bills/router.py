from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Query, Request

from app.integrations.fineract.adapter import CoreBankingAdapter
from app.modules.accounts.dependencies import get_sandbox_core_adapter
from app.modules.bills.schemas import (
    BillCatalogResponse,
    BillPaymentResponse,
    BillPayRequest,
    BillVerifyRequest,
    BillVerifyResponse,
)
from app.modules.bills.service import (
    get_catalog,
    list_bill_payments,
    pay_bill,
    verify_bill_recipient,
)
from app.modules.identity.router import CurrentUser, DatabaseSession

router = APIRouter(prefix="/bills", tags=["Bills & Utilities"])
SandboxCoreAdapter = Annotated[CoreBankingAdapter, Depends(get_sandbox_core_adapter)]


@router.get("/catalog", response_model=BillCatalogResponse)
def bills_catalog() -> BillCatalogResponse:
    return get_catalog()


@router.post("/verify", response_model=BillVerifyResponse)
def bills_verify(
    data: BillVerifyRequest,
    _authenticated: CurrentUser,
) -> BillVerifyResponse:
    return verify_bill_recipient(data)


@router.post("/pay", response_model=BillPaymentResponse, status_code=201)
def bills_pay(
    data: BillPayRequest,
    authenticated: CurrentUser,
    session: DatabaseSession,
    request: Request,
    adapter: SandboxCoreAdapter,
    idempotency_key: Annotated[UUID, Header(alias="Idempotency-Key")],
) -> BillPaymentResponse:
    return pay_bill(
        session,
        authenticated,
        data,
        idempotency_key,
        adapter,
        request.app.state.settings,
    )


@router.get("/payments", response_model=list[BillPaymentResponse])
def bills_history(
    authenticated: CurrentUser,
    session: DatabaseSession,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
) -> list[BillPaymentResponse]:
    return list_bill_payments(session, authenticated.user.id, limit=limit)
