from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Query, Request

from app.integrations.fineract.adapter import CoreBankingAdapter
from app.modules.accounts.dependencies import get_sandbox_core_adapter
from app.modules.events.schemas import (
    EventCreateRequest,
    EventResponse,
    EventTicketResponse,
    TicketCheckInRequest,
    TicketPurchaseRequest,
)
from app.modules.events.service import (
    check_in_ticket,
    create_event,
    get_event_detail,
    list_events,
    list_my_tickets,
    purchase_tickets,
)
from app.modules.identity.router import CurrentUser, DatabaseSession

router = APIRouter(prefix="/events", tags=["Event Ticketing"])
SandboxCoreAdapter = Annotated[CoreBankingAdapter, Depends(get_sandbox_core_adapter)]


@router.get("", response_model=list[EventResponse])
def events_list(
    authenticated: CurrentUser,
    session: DatabaseSession,
    q: Annotated[str | None, Query(max_length=80)] = None,
    mine: bool = False,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
) -> list[EventResponse]:
    return list_events(session, authenticated.user.id, query=q, mine=mine, limit=limit)


@router.post("", response_model=EventResponse, status_code=201)
def events_create(
    data: EventCreateRequest,
    authenticated: CurrentUser,
    session: DatabaseSession,
    request: Request,
) -> EventResponse:
    return create_event(session, authenticated, data, request.app.state.settings)


@router.get("/tickets/me", response_model=list[EventTicketResponse])
def my_tickets(
    authenticated: CurrentUser,
    session: DatabaseSession,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
) -> list[EventTicketResponse]:
    return list_my_tickets(session, authenticated.user.id, limit=limit)


@router.get("/{event_id}", response_model=EventResponse)
def events_detail(
    event_id: UUID,
    authenticated: CurrentUser,
    session: DatabaseSession,
) -> EventResponse:
    return get_event_detail(session, authenticated.user.id, event_id)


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


@router.post("/{event_id}/check-in", response_model=EventTicketResponse)
def events_check_in(
    event_id: UUID,
    data: TicketCheckInRequest,
    authenticated: CurrentUser,
    session: DatabaseSession,
) -> EventTicketResponse:
    return check_in_ticket(session, authenticated, event_id, data.ticket_code)
