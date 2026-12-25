from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Query, Request
from fastapi.responses import HTMLResponse

from app.integrations.fineract.adapter import CoreBankingAdapter
from app.modules.accounts.dependencies import get_sandbox_core_adapter
from app.modules.events.checkout_page import render_event_checkout_html
from app.modules.events.schemas import (
    EventCreateRequest,
    EventResponse,
    EventTicketResponse,
    EventWithdrawalResponse,
    PublicCheckoutConfirmResponse,
    PublicCheckoutCreateRequest,
    PublicCheckoutSessionResponse,
    PublicEventResponse,
    TicketCheckInRequest,
    TicketPurchaseRequest,
)
from app.modules.events.service import (
    check_in_ticket,
    confirm_public_checkout,
    create_event,
    create_public_checkout,
    get_event_detail,
    get_public_event,
    list_events,
    list_my_tickets,
    purchase_tickets,
    withdraw_event_funds,
)
from app.modules.identity.router import CurrentUser, DatabaseSession

router = APIRouter(prefix="/events", tags=["Event Ticketing"])
public_web_router = APIRouter(tags=["Public Event Checkout"])
SandboxCoreAdapter = Annotated[CoreBankingAdapter, Depends(get_sandbox_core_adapter)]


@router.get("", response_model=list[EventResponse])
def events_list(
    authenticated: CurrentUser,
    session: DatabaseSession,
    request: Request,
    adapter: SandboxCoreAdapter,
    q: Annotated[str | None, Query(max_length=80)] = None,
    mine: bool = False,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
) -> list[EventResponse]:
    return list_events(
        session,
        authenticated.user.id,
        request.app.state.settings,
        adapter=adapter if mine else None,
        query=q,
        mine=mine,
        limit=limit,
    )


@router.post("", response_model=EventResponse, status_code=201)
def events_create(
    data: EventCreateRequest,
    authenticated: CurrentUser,
    session: DatabaseSession,
    request: Request,
    adapter: SandboxCoreAdapter,
) -> EventResponse:
    return create_event(session, authenticated, data, adapter, request.app.state.settings)


@router.get("/tickets/me", response_model=list[EventTicketResponse])
def my_tickets(
    authenticated: CurrentUser,
    session: DatabaseSession,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
) -> list[EventTicketResponse]:
    return list_my_tickets(session, authenticated.user.id, limit=limit)


@router.get("/public/{event_code}", response_model=PublicEventResponse)
def public_event_info(
    event_code: str,
    session: DatabaseSession,
    request: Request,
) -> PublicEventResponse:
    return get_public_event(session, event_code, request.app.state.settings)


@router.post(
    "/public/{event_code}/checkout",
    response_model=PublicCheckoutSessionResponse,
    status_code=201,
)
def public_event_checkout_create(
    event_code: str,
    data: PublicCheckoutCreateRequest,
    session: DatabaseSession,
    request: Request,
) -> PublicCheckoutSessionResponse:
    return create_public_checkout(session, event_code, data, request.app.state.settings)


@router.post(
    "/public/checkout/{checkout_code}/confirm",
    response_model=PublicCheckoutConfirmResponse,
)
def public_event_checkout_confirm(
    checkout_code: str,
    session: DatabaseSession,
    request: Request,
    adapter: SandboxCoreAdapter,
) -> PublicCheckoutConfirmResponse:
    return confirm_public_checkout(session, checkout_code, adapter, request.app.state.settings)


@router.get("/{event_id}", response_model=EventResponse)
def events_detail(
    event_id: UUID,
    authenticated: CurrentUser,
    session: DatabaseSession,
    request: Request,
    adapter: SandboxCoreAdapter,
) -> EventResponse:
    return get_event_detail(
        session,
        authenticated.user.id,
        event_id,
        request.app.state.settings,
        adapter=adapter,
    )


@router.post("/{event_id}/purchase", response_model=list[EventTicketResponse], status_code=201)
def events_purchase(
    event_id: UUID,
    data: TicketPurchaseRequest,
    authenticated: CurrentUser,
    session: DatabaseSession,
    request: Request,
    adapter: SandboxCoreAdapter,
    idempotency_key: Annotated[UUID, Header(alias="Idempotency-Key")],
) -> list[EventTicketResponse]:
    return purchase_tickets(
        session,
        authenticated,
        event_id,
        data,
        idempotency_key,
        adapter,
        request.app.state.settings,
    )


@router.post("/{event_id}/withdraw", response_model=EventWithdrawalResponse, status_code=201)
def events_withdraw(
    event_id: UUID,
    authenticated: CurrentUser,
    session: DatabaseSession,
    request: Request,
    adapter: SandboxCoreAdapter,
    idempotency_key: Annotated[UUID, Header(alias="Idempotency-Key")],
) -> EventWithdrawalResponse:
    return withdraw_event_funds(
        session,
        authenticated,
        event_id,
        idempotency_key,
        adapter,
        request.app.state.settings,
    )


@router.post("/{event_id}/check-in", response_model=EventTicketResponse)
def events_check_in(
    event_id: UUID,
    data: TicketCheckInRequest,
    authenticated: CurrentUser,
    session: DatabaseSession,
) -> EventTicketResponse:
    return check_in_ticket(session, authenticated, event_id, data.ticket_code)


@public_web_router.get("/pay/event/{event_code}", response_class=HTMLResponse)
def public_event_checkout_page(
    event_code: str,
    tier: Annotated[str | None, Query(max_length=64)] = None,
) -> HTMLResponse:
    return HTMLResponse(content=render_event_checkout_html(event_code, tier))
