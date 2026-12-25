import hashlib
import re
import secrets
from datetime import UTC, datetime
from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.errors import ApplicationError
from app.core.tier_policy import MAX_AMOUNT, business_day
from app.database.models import OutboxEvent
from app.integrations.fineract.adapter import AccountReference, CoreBankingAdapter
from app.integrations.fineract.errors import CoreBankingError, CoreRejected
from app.modules.accounts.models import CoreAccountMapping, CoreCustomerMapping, CoreOnboarding
from app.modules.events.models import Event, EventTicket, EventTicketTier
from app.modules.events.schemas import (
    EventCreateRequest,
    EventResponse,
    EventTicketResponse,
    EventTierResponse,
    TicketPurchaseRequest,
)
from app.modules.identity.authorization import lock_authorized_actor
from app.modules.identity.models import User
from app.modules.identity.service import AuthenticatedUser


def _parse_tier_price(value: str) -> Decimal:
    trimmed = value.strip()
    if not re.fullmatch(r"[0-9]{1,16}(?:\.[0-9]{1,2})?", trimmed):
        raise ApplicationError(
            "invalid_amount", "Use a nonnegative two-decimal NGN tier price.", 422
        )
    amount = Decimal(trimmed)
    if not amount.is_finite() or amount < 0 or amount > MAX_AMOUNT:
        raise ApplicationError(
            "invalid_amount", "Use a nonnegative two-decimal NGN tier price.", 422
        )
    return amount.quantize(Decimal("0.01"))


def _require_ready_reference(session: Session, user_id: UUID) -> AccountReference:
    onboarding = session.get(CoreOnboarding, user_id)
    customer = session.get(CoreCustomerMapping, user_id)
    mapping = session.scalar(
        select(CoreAccountMapping).where(
            CoreAccountMapping.user_id == user_id,
            CoreAccountMapping.purpose == "primary_wallet",
        )
    )
    if onboarding is None or onboarding.state != "READY" or customer is None or mapping is None:
        raise ApplicationError(
            "account_not_ready",
            "Verify your BVN and activate your Credify wallet first.",
            409,
        )
    return AccountReference(
        office_id=customer.office_id,
        client_id=customer.core_client_id,
        account_id=mapping.core_account_id,
    )


def create_event(
    session: Session,
    authenticated: AuthenticatedUser,
    data: EventCreateRequest,
    settings: Settings,
) -> EventResponse:
    if not settings.demo_sandbox_enabled or settings.environment != "development":
        raise ApplicationError("sandbox_disabled", "Event ticketing is not enabled.", 503)

    starts_at = (
        data.starts_at.replace(tzinfo=UTC)
        if data.starts_at.tzinfo is None
        else data.starts_at.astimezone(UTC)
    )
    parsed_tiers = [
        (
            tier.name.strip(),
            tier.description.strip(),
            _parse_tier_price(tier.price),
            tier.quantity,
        )
        for tier in data.tiers
    ]

    with session.begin():
        actor = lock_authorized_actor(session, authenticated)
        _require_ready_reference(session, actor.id)
        code = f"EVT-{secrets.token_hex(3).upper()}"
        event = Event(
            organizer_user_id=actor.id,
            code=code,
            title=data.title.strip(),
            description=data.description.strip(),
            venue=data.venue.strip(),
            category=data.category.strip(),
            starts_at=starts_at,
            expected_attendance=data.expected_attendance,
            status="PUBLISHED",
        )
        session.add(event)
        session.flush()
        tier_rows: list[EventTicketTier] = []
        for idx, (name, desc, price, qty) in enumerate(parsed_tiers):
            tier_row = EventTicketTier(
                event_id=event.id,
                name=name,
                description=desc,
                price_ngn=price,
                quantity_total=qty,
                quantity_sold=0,
                sort_order=idx,
            )
            session.add(tier_row)
            tier_rows.append(tier_row)
        session.flush()
        session.add(
            OutboxEvent(
                event_type="event.published",
                aggregate_type="event",
                aggregate_id=event.id,
                topic="credify.event.events",
                payload={"event_id": str(event.id), "code": event.code, "tiers": len(tier_rows)},
            )
        )
        return _event_response(
            event,
            tier_rows,
            organizer_name=actor.full_name,
            viewer_id=actor.id,
            revenue=Decimal("0.00"),
        )


def list_events(
    session: Session,
    viewer_id: UUID,
    *,
    query: str | None = None,
    mine: bool = False,
    limit: int = 50,
) -> list[EventResponse]:
    stmt = select(Event).where(Event.status == "PUBLISHED")
    if mine:
        stmt = stmt.where(Event.organizer_user_id == viewer_id)
    if query and query.strip():
        like = f"%{query.strip()}%"
        stmt = stmt.where(
            or_(
                Event.title.ilike(like),
                Event.venue.ilike(like),
                Event.code.ilike(like),
                Event.category.ilike(like),
            )
        )
    events = session.scalars(
        stmt.order_by(Event.starts_at.asc(), Event.created_at.desc()).limit(limit)
    ).all()
    if not events:
        return []
    event_ids = [e.id for e in events]
    organizer_ids = {e.organizer_user_id for e in events}
    organizers = {
        u.id: u.full_name
        for u in session.scalars(select(User).where(User.id.in_(organizer_ids))).all()
    }
    tiers_by_event: dict[UUID, list[EventTicketTier]] = {eid: [] for eid in event_ids}
    for tier in session.scalars(
        select(EventTicketTier)
        .where(EventTicketTier.event_id.in_(event_ids))
        .order_by(EventTicketTier.sort_order.asc(), EventTicketTier.id.asc())
    ).all():
        tiers_by_event[tier.event_id].append(tier)

    return [
        _event_response(
            event,
            tiers_by_event[event.id],
            organizer_name=organizers.get(event.organizer_user_id, "Credify Host"),
            viewer_id=viewer_id,
            revenue=_tiers_revenue(tiers_by_event[event.id])
            if event.organizer_user_id == viewer_id
            else None,
        )
        for event in events
    ]


def get_event_detail(session: Session, viewer_id: UUID, event_id: UUID) -> EventResponse:
    event = session.get(Event, event_id)
    if event is None:
        raise ApplicationError("event_not_found", "Event not found.", 404)
    organizer = session.get(User, event.organizer_user_id)
    tiers = session.scalars(
        select(EventTicketTier)
        .where(EventTicketTier.event_id == event.id)
        .order_by(EventTicketTier.sort_order.asc(), EventTicketTier.id.asc())
    ).all()
    return _event_response(
        event,
        list(tiers),
        organizer_name=organizer.full_name if organizer else "Credify Host",
        viewer_id=viewer_id,
        revenue=_tiers_revenue(tiers) if event.organizer_user_id == viewer_id else None,
    )


def purchase_tickets(
    session: Session,
    authenticated: AuthenticatedUser,
    event_id: UUID,
    data: TicketPurchaseRequest,
    idempotency_key: UUID,
    adapter: CoreBankingAdapter,
    settings: Settings,
) -> list[EventTicketResponse]:
    if not settings.demo_sandbox_enabled or settings.environment != "development":
        raise ApplicationError("sandbox_disabled", "Ticket purchases are not enabled.", 503)

    key_hash = hashlib.sha256(str(idempotency_key).encode("ascii")).hexdigest()
    with session.begin():
        event = session.get(Event, event_id)
        if event is None or event.status != "PUBLISHED":
            raise ApplicationError("event_not_found", "Event not found.", 404)
        organizer_id = event.organizer_user_id

    with session.begin():
        actor = lock_authorized_actor(
            session,
            authenticated,
            subject_id=organizer_id if organizer_id != authenticated.user.id else None,
        )
        existing = session.scalars(
            select(EventTicket)
            .where(
                EventTicket.buyer_user_id == actor.id,
                EventTicket.idempotency_key_hash == key_hash,
            )
            .order_by(EventTicket.ticket_index.asc())
        ).all()
        if existing:
            event_row = session.get(Event, existing[0].event_id)
            tier_row = session.get(EventTicketTier, existing[0].tier_id)
            return [_ticket_response(t, event_row, tier_row) for t in existing]

        event = session.scalar(select(Event).where(Event.id == event_id).with_for_update())
        if event is None or event.status != "PUBLISHED":
            raise ApplicationError("event_not_found", "Event not found.", 404)
        tier = session.scalar(
            select(EventTicketTier)
            .where(EventTicketTier.id == data.tier_id, EventTicketTier.event_id == event.id)
            .with_for_update()
        )
        if tier is None:
            raise ApplicationError("tier_not_found", "Selected ticket tier not found.", 404)
        remaining = tier.quantity_total - tier.quantity_sold
        if data.quantity > remaining:
            raise ApplicationError(
                "tickets_sold_out",
                f"Only {remaining} ticket(s) left in {tier.name}.",
                409,
            )
        total_amount = (tier.price_ngn * Decimal(data.quantity)).quantize(Decimal("0.01"))
        if total_amount > 0 and actor.id == event.organizer_user_id:
            raise ApplicationError(
                "self_purchase_blocked",
                "You are the organizer of this event. Use another account to buy paid tickets.",
                409,
            )
        buyer_ref = _require_ready_reference(session, actor.id)
        organizer_ref = _require_ready_reference(session, event.organizer_user_id)
        unit_price = tier.price_ngn
        tier_id = tier.id

    core_detail_id: int | None = None
    if total_amount > 0:
        today = business_day(datetime.now(UTC))
        try:
            receipt = adapter.submit_transfer(
                sender=buyer_ref,
                recipient=organizer_ref,
                amount=total_amount,
                currency="NGN",
                on_date=today,
                transfer_id=uuid4(),
                operation_key=idempotency_key,
            )
            core_detail_id = receipt.detail_id
        except CoreRejected:
            raise ApplicationError(
                "insufficient_balance",
                "Insufficient wallet balance to buy these tickets.",
                409,
            ) from None
        except CoreBankingError:
            raise ApplicationError(
                "ticket_payment_unavailable",
                "Could not process ticket payment right now. Try again.",
                503,
            ) from None

    with session.begin():
        event = session.scalar(select(Event).where(Event.id == event_id).with_for_update())
        tier = session.scalar(
            select(EventTicketTier).where(EventTicketTier.id == tier_id).with_for_update()
        )
        if event is None or tier is None:
            raise ApplicationError("event_not_found", "Event not found.", 404)
        tier.quantity_sold += data.quantity
        created: list[EventTicket] = []
        for idx in range(data.quantity):
            code = f"CRDTKT-{secrets.token_hex(4).upper()}"
            ticket = EventTicket(
                event_id=event.id,
                tier_id=tier.id,
                buyer_user_id=authenticated.user.id,
                attendee_name=data.attendee_name.strip(),
                ticket_code=code,
                amount_ngn=unit_price,
                currency="NGN",
                status="VALID",
                core_detail_id=core_detail_id,
                idempotency_key_hash=key_hash,
                ticket_index=idx,
            )
            session.add(ticket)
            created.append(ticket)
        session.flush()
        session.add(
            OutboxEvent(
                event_type="event.tickets_purchased",
                aggregate_type="event",
                aggregate_id=event.id,
                topic="credify.event.events",
                payload={
                    "event_id": str(event.id),
                    "tier_id": str(tier.id),
                    "quantity": data.quantity,
                    "total_amount": format(total_amount, ".2f"),
                },
            )
        )
        return [_ticket_response(t, event, tier) for t in created]


def list_my_tickets(
    session: Session, buyer_id: UUID, *, limit: int = 50
) -> list[EventTicketResponse]:
    rows = session.execute(
        select(EventTicket, Event, EventTicketTier)
        .join(Event, EventTicket.event_id == Event.id)
        .join(EventTicketTier, EventTicket.tier_id == EventTicketTier.id)
        .where(EventTicket.buyer_user_id == buyer_id)
        .order_by(EventTicket.created_at.desc())
        .limit(limit)
    ).all()
    return [_ticket_response(ticket, event, tier) for ticket, event, tier in rows]


def check_in_ticket(
    session: Session,
    authenticated: AuthenticatedUser,
    event_id: UUID,
    ticket_code: str,
) -> EventTicketResponse:
    cleaned = ticket_code.strip().upper()
    with session.begin():
        actor = lock_authorized_actor(session, authenticated)
        event = session.get(Event, event_id)
        if event is None:
            raise ApplicationError("event_not_found", "Event not found.", 404)
        if event.organizer_user_id != actor.id:
            raise ApplicationError(
                "forbidden", "Only the event organizer can check in tickets.", 403
            )
        ticket = session.scalar(
            select(EventTicket)
            .where(EventTicket.event_id == event.id, EventTicket.ticket_code == cleaned)
            .with_for_update()
        )
        if ticket is None:
            raise ApplicationError("ticket_not_found", "Ticket code not found for this event.", 404)
        if ticket.status == "CHECKED_IN":
            raise ApplicationError(
                "already_checked_in", "This ticket has already been checked in.", 409
            )
        ticket.status = "CHECKED_IN"
        ticket.checked_in_at = datetime.now(UTC)
        tier = session.get(EventTicketTier, ticket.tier_id)
        return _ticket_response(ticket, event, tier)


def _tiers_revenue(tiers: list[EventTicketTier]) -> Decimal:
    total = Decimal("0.00")
    for tier in tiers:
        total += tier.price_ngn * Decimal(tier.quantity_sold)
    return total.quantize(Decimal("0.01"))


def _event_response(
    event: Event,
    tiers: list[EventTicketTier],
    *,
    organizer_name: str,
    viewer_id: UUID,
    revenue: Decimal | None,
) -> EventResponse:
    return EventResponse(
        id=event.id,
        code=event.code,
        organizer_user_id=event.organizer_user_id,
        organizer_name=organizer_name,
        title=event.title,
        description=event.description,
        venue=event.venue,
        category=event.category,
        starts_at=event.starts_at,
        expected_attendance=event.expected_attendance,
        status=event.status,
        total_capacity=sum(t.quantity_total for t in tiers),
        total_sold=sum(t.quantity_sold for t in tiers),
        total_revenue=format(revenue, ".2f") if revenue is not None else None,
        is_organizer=event.organizer_user_id == viewer_id,
        tiers=[
            EventTierResponse(
                id=t.id,
                name=t.name,
                description=t.description,
                price=format(t.price_ngn, ".2f"),
                quantity_total=t.quantity_total,
                quantity_sold=t.quantity_sold,
                quantity_remaining=max(0, t.quantity_total - t.quantity_sold),
            )
            for t in tiers
        ],
        created_at=event.created_at,
    )


def _ticket_response(
    ticket: EventTicket, event: Event, tier: EventTicketTier
) -> EventTicketResponse:
    return EventTicketResponse(
        id=ticket.id,
        event_id=event.id,
        event_title=event.title,
        event_venue=event.venue,
        event_starts_at=event.starts_at,
        tier_id=tier.id,
        tier_name=tier.name,
        attendee_name=ticket.attendee_name,
        ticket_code=ticket.ticket_code,
        amount=format(ticket.amount_ngn, ".2f"),
        status=ticket.status,
        created_at=ticket.created_at,
        checked_in_at=ticket.checked_in_at,
    )
