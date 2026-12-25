import hashlib
import re
import secrets
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.errors import ApplicationError
from app.core.tier_policy import MAX_AMOUNT, business_day
from app.database.models import OutboxEvent
from app.integrations.fineract.adapter import AccountReference, CoreBankingAdapter
from app.integrations.fineract.errors import CoreBankingError, CoreRejected
from app.modules.accounts.models import CoreAccountMapping, CoreCustomerMapping, CoreOnboarding
from app.modules.events.models import (
    Event,
    EventCheckoutSession,
    EventTicket,
    EventTicketTier,
    EventWithdrawal,
)
from app.modules.events.schemas import (
    EventCreateRequest,
    EventResponse,
    EventTicketResponse,
    EventTierResponse,
    EventWithdrawalResponse,
    PublicCheckoutConfirmResponse,
    PublicCheckoutCreateRequest,
    PublicCheckoutSessionResponse,
    PublicEventResponse,
    TicketPurchaseRequest,
)
from app.modules.identity.authorization import lock_authorized_actor
from app.modules.identity.models import User
from app.modules.identity.service import AuthenticatedUser

EXPIRY_DAYS: dict[str, int] = {
    "2_weeks": 14,
    "3_weeks": 21,
    "1_month": 30,
    "2_months": 60,
}

CHECKOUT_TTL_MINUTES = 15


def _format_event_account_number(core_account_id: int) -> str:
    return f"82{core_account_id:08d}"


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


def _provision_event_subwallet(
    adapter: CoreBankingAdapter,
    organizer_ref: AccountReference,
    settings: Settings,
) -> tuple[int, str]:
    """Create, approve, and activate a dedicated NGN savings sub-wallet for the event."""
    today = business_day(datetime.now(UTC))
    try:
        account_id = adapter.create_savings_account(
            external_id=uuid4(),
            client_id=organizer_ref.client_id,
            product_id=settings.fineract_product_id,
            submitted_on=today,
            operation_key=uuid4(),
        )
        adapter.approve_account(account_id, today, uuid4())
        adapter.activate_account(account_id, today, uuid4())
    except CoreBankingError:
        raise ApplicationError(
            "event_wallet_unavailable",
            "Could not initialize the event sub-wallet right now. Please try again.",
            503,
        ) from None
    return account_id, _format_event_account_number(account_id)


def _event_expires_at(event: Event) -> datetime:
    if event.expires_at is not None:
        return event.expires_at
    days = EXPIRY_DAYS.get(event.expiry_option, 30)
    return event.created_at + timedelta(days=days)


def _is_expired(event: Event, now: datetime | None = None) -> bool:
    check_now = now or datetime.now(UTC)
    exp = _event_expires_at(event)
    if exp.tzinfo is None:
        exp = exp.replace(tzinfo=UTC)
    return check_now >= exp


def _subwallet_balance_or_zero(adapter: CoreBankingAdapter | None, event: Event) -> Decimal | None:
    if adapter is None or event.subwallet_core_account_id is None:
        return None
    try:
        account = adapter.get_account(event.subwallet_core_account_id)
        return account.summary.balance.quantize(Decimal("0.01"))
    except CoreBankingError:
        return None


def _share_urls(base_url: str, event_code: str, tier_id: UUID | None = None) -> str:
    clean = base_url.rstrip("/")
    if tier_id is None:
        return f"{clean}/pay/event/{event_code}"
    return f"{clean}/pay/event/{event_code}?tier={tier_id}"


def create_event(
    session: Session,
    authenticated: AuthenticatedUser,
    data: EventCreateRequest,
    adapter: CoreBankingAdapter,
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
    expiry_days = EXPIRY_DAYS[data.expiry_option]

    with session.begin():
        actor = lock_authorized_actor(session, authenticated)
        organizer_ref = _require_ready_reference(session, actor.id)
        organizer_name = actor.full_name

    subwallet_id, subwallet_account_no = _provision_event_subwallet(
        adapter, organizer_ref, settings
    )
    now = datetime.now(UTC)
    expires_at = now + timedelta(days=expiry_days)

    with session.begin():
        code = f"EVT-{secrets.token_hex(3).upper()}"
        event = Event(
            organizer_user_id=authenticated.user.id,
            code=code,
            title=data.title.strip(),
            description=data.description.strip(),
            venue=data.venue.strip(),
            category=data.category.strip(),
            starts_at=starts_at,
            expected_attendance=data.expected_attendance,
            status="PUBLISHED",
            expiry_option=data.expiry_option,
            expires_at=expires_at,
            subwallet_core_account_id=subwallet_id,
            subwallet_account_number=subwallet_account_no,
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
                payload={
                    "event_id": str(event.id),
                    "code": event.code,
                    "tiers": len(tier_rows),
                    "expiry_option": event.expiry_option,
                },
            )
        )
        return _event_response(
            event,
            tier_rows,
            organizer_name=organizer_name,
            viewer_id=authenticated.user.id,
            revenue=Decimal("0.00"),
            subwallet_balance=Decimal("0.00"),
            total_withdrawn=Decimal("0.00"),
            public_base_url=settings.public_base_url,
        )


def list_events(
    session: Session,
    viewer_id: UUID,
    settings: Settings,
    *,
    adapter: CoreBankingAdapter | None = None,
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
        stmt.order_by(Event.created_at.desc(), Event.starts_at.asc()).limit(limit)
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

    withdrawn_by_event = dict(
        session.execute(
            select(EventWithdrawal.event_id, func.coalesce(func.sum(EventWithdrawal.amount_ngn), 0))
            .where(EventWithdrawal.event_id.in_(event_ids))
            .group_by(EventWithdrawal.event_id)
        ).all()
    )

    results: list[EventResponse] = []
    for event in events:
        is_org = event.organizer_user_id == viewer_id
        sub_bal = _subwallet_balance_or_zero(adapter, event) if (is_org and mine) else None
        withdrawn = (
            Decimal(withdrawn_by_event.get(event.id, Decimal("0.00"))).quantize(Decimal("0.01"))
            if is_org
            else None
        )
        results.append(
            _event_response(
                event,
                tiers_by_event[event.id],
                organizer_name=organizers.get(event.organizer_user_id, "Credify Host"),
                viewer_id=viewer_id,
                revenue=_tiers_revenue(tiers_by_event[event.id]) if is_org else None,
                subwallet_balance=sub_bal,
                total_withdrawn=withdrawn,
                public_base_url=settings.public_base_url,
            )
        )
    return results


def get_event_detail(
    session: Session,
    viewer_id: UUID,
    event_id: UUID,
    settings: Settings,
    *,
    adapter: CoreBankingAdapter | None = None,
) -> EventResponse:
    event = session.get(Event, event_id)
    if event is None:
        raise ApplicationError("event_not_found", "Event not found.", 404)
    organizer = session.get(User, event.organizer_user_id)
    tiers = list(
        session.scalars(
            select(EventTicketTier)
            .where(EventTicketTier.event_id == event.id)
            .order_by(EventTicketTier.sort_order.asc(), EventTicketTier.id.asc())
        ).all()
    )
    is_org = event.organizer_user_id == viewer_id
    withdrawn = (
        Decimal(
            session.scalar(
                select(func.coalesce(func.sum(EventWithdrawal.amount_ngn), 0)).where(
                    EventWithdrawal.event_id == event.id
                )
            )
            or 0
        ).quantize(Decimal("0.01"))
        if is_org
        else None
    )
    sub_bal = _subwallet_balance_or_zero(adapter, event) if is_org else None
    return _event_response(
        event,
        tiers,
        organizer_name=organizer.full_name if organizer else "Credify Host",
        viewer_id=viewer_id,
        revenue=_tiers_revenue(tiers) if is_org else None,
        subwallet_balance=sub_bal,
        total_withdrawn=withdrawn,
        public_base_url=settings.public_base_url,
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
        if _is_expired(event):
            raise ApplicationError(
                "event_expired", "Ticket sales for this event have expired.", 409
            )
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
        # Settle into the dedicated Event Sub-Wallet so organizer withdraws from dashboard.
        recipient_ref = (
            AccountReference(
                office_id=organizer_ref.office_id,
                client_id=organizer_ref.client_id,
                account_id=event.subwallet_core_account_id,
            )
            if event.subwallet_core_account_id is not None
            else organizer_ref
        )
        unit_price = tier.price_ngn
        tier_id = tier.id

    core_detail_id: int | None = None
    if total_amount > 0:
        today = business_day(datetime.now(UTC))
        try:
            receipt = adapter.submit_transfer(
                sender=buyer_ref,
                recipient=recipient_ref,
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


def withdraw_event_funds(
    session: Session,
    authenticated: AuthenticatedUser,
    event_id: UUID,
    idempotency_key: UUID,
    adapter: CoreBankingAdapter,
    settings: Settings,
) -> EventWithdrawalResponse:
    """Transfer all settled funds from an event's sub-wallet into the organizer's main wallet."""
    if not settings.demo_sandbox_enabled or settings.environment != "development":
        raise ApplicationError("sandbox_disabled", "Event withdrawals are not enabled.", 503)

    key_hash = hashlib.sha256(str(idempotency_key).encode("ascii")).hexdigest()
    with session.begin():
        actor = lock_authorized_actor(session, authenticated)
        event = session.scalar(select(Event).where(Event.id == event_id).with_for_update())
        if event is None:
            raise ApplicationError("event_not_found", "Event not found.", 404)
        if event.organizer_user_id != actor.id:
            raise ApplicationError(
                "forbidden", "Only the event organizer can withdraw event funds.", 403
            )
        existing = session.scalar(
            select(EventWithdrawal).where(
                EventWithdrawal.event_id == event.id,
                EventWithdrawal.idempotency_key_hash == key_hash,
            )
        )
        organizer_ref = _require_ready_reference(session, actor.id)
        if event.subwallet_core_account_id is None:
            raise ApplicationError(
                "no_event_subwallet",
                "This event already settled funds directly to your main wallet.",
                409,
            )
        subwallet_ref = AccountReference(
            office_id=organizer_ref.office_id,
            client_id=organizer_ref.client_id,
            account_id=event.subwallet_core_account_id,
        )
        existing_data = (
            (existing.id, existing.reference, existing.amount_ngn, existing.created_at)
            if existing is not None
            else None
        )

    if existing_data is not None:
        sub_acct = adapter.get_account(subwallet_ref.account_id)
        main_acct = adapter.get_account(organizer_ref.account_id)
        return EventWithdrawalResponse(
            id=existing_data[0],
            event_id=event_id,
            reference=existing_data[1],
            amount=format(existing_data[2], ".2f"),
            event_subwallet_balance=format(sub_acct.summary.balance, ".2f"),
            main_wallet_balance=format(main_acct.summary.balance, ".2f"),
            created_at=existing_data[3],
        )

    try:
        sub_account = adapter.get_account(subwallet_ref.account_id)
    except CoreBankingError:
        raise ApplicationError(
            "withdrawal_unavailable", "Could not read event wallet balance right now.", 503
        ) from None

    available = sub_account.summary.balance.quantize(Decimal("0.01"))
    if available <= Decimal("0.00"):
        raise ApplicationError(
            "nothing_to_withdraw",
            "There are no funds available to withdraw from this event wallet yet.",
            409,
        )

    today = business_day(datetime.now(UTC))
    try:
        receipt = adapter.submit_transfer(
            sender=subwallet_ref,
            recipient=organizer_ref,
            amount=available,
            currency="NGN",
            on_date=today,
            transfer_id=uuid4(),
            operation_key=idempotency_key,
        )
    except CoreBankingError:
        raise ApplicationError(
            "withdrawal_unavailable",
            "Could not complete event payout withdrawal right now. Please try again.",
            503,
        ) from None

    reference = f"CRD-EVW-{uuid4().hex[:8].upper()}"
    with session.begin():
        row = EventWithdrawal(
            event_id=event_id,
            organizer_user_id=authenticated.user.id,
            amount_ngn=available,
            currency="NGN",
            reference=reference,
            core_detail_id=receipt.detail_id,
            idempotency_key_hash=key_hash,
        )
        session.add(row)
        session.flush()
        session.add(
            OutboxEvent(
                event_type="event.payout_withdrawn",
                aggregate_type="event",
                aggregate_id=event_id,
                topic="credify.event.events",
                payload={
                    "event_id": str(event_id),
                    "reference": reference,
                    "amount": format(available, ".2f"),
                },
            )
        )
        created_id = row.id
        created_at = row.created_at

    sub_after = adapter.get_account(subwallet_ref.account_id)
    main_after = adapter.get_account(organizer_ref.account_id)
    return EventWithdrawalResponse(
        id=created_id,
        event_id=event_id,
        reference=reference,
        amount=format(available, ".2f"),
        event_subwallet_balance=format(sub_after.summary.balance, ".2f"),
        main_wallet_balance=format(main_after.summary.balance, ".2f"),
        created_at=created_at,
    )


def get_public_event(session: Session, event_code: str, settings: Settings) -> PublicEventResponse:
    cleaned = event_code.strip().upper()
    event = session.scalar(select(Event).where(Event.code == cleaned, Event.status == "PUBLISHED"))
    if event is None:
        raise ApplicationError("event_not_found", "Event link not found.", 404)
    organizer = session.get(User, event.organizer_user_id)
    tiers = list(
        session.scalars(
            select(EventTicketTier)
            .where(EventTicketTier.event_id == event.id)
            .order_by(EventTicketTier.sort_order.asc(), EventTicketTier.id.asc())
        ).all()
    )
    return PublicEventResponse(
        id=event.id,
        code=event.code,
        organizer_name=organizer.full_name if organizer else "Credify Host",
        title=event.title,
        description=event.description,
        venue=event.venue,
        category=event.category,
        starts_at=event.starts_at,
        expected_attendance=event.expected_attendance,
        expiry_option=event.expiry_option,
        expires_at=_event_expires_at(event),
        is_expired=_is_expired(event),
        tiers=[
            EventTierResponse(
                id=t.id,
                name=t.name,
                description=t.description,
                price=format(t.price_ngn, ".2f"),
                quantity_total=t.quantity_total,
                quantity_sold=t.quantity_sold,
                quantity_remaining=max(0, t.quantity_total - t.quantity_sold),
                share_url=_share_urls(settings.public_base_url, event.code, t.id),
            )
            for t in tiers
        ],
    )


def create_public_checkout(
    session: Session,
    event_code: str,
    data: PublicCheckoutCreateRequest,
    settings: Settings,
) -> PublicCheckoutSessionResponse:
    if not settings.demo_sandbox_enabled or settings.environment != "development":
        raise ApplicationError("sandbox_disabled", "Public checkout is not enabled.", 503)

    cleaned = event_code.strip().upper()
    with session.begin():
        event = session.scalar(
            select(Event).where(Event.code == cleaned, Event.status == "PUBLISHED")
        )
        if event is None:
            raise ApplicationError("event_not_found", "Event link not found.", 404)
        if _is_expired(event):
            raise ApplicationError("event_expired", "This event checkout link has expired.", 409)
        tier = session.scalar(
            select(EventTicketTier).where(
                EventTicketTier.id == data.tier_id, EventTicketTier.event_id == event.id
            )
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

        payment_acct = event.subwallet_account_number
        if payment_acct is None:
            org_mapping = session.scalar(
                select(CoreAccountMapping).where(
                    CoreAccountMapping.user_id == event.organizer_user_id,
                    CoreAccountMapping.purpose == "primary_wallet",
                )
            )
            payment_acct = (
                org_mapping.account_number
                if org_mapping and org_mapping.account_number
                else "8200000001"
            )

        amount = (tier.price_ngn * Decimal(data.quantity)).quantize(Decimal("0.01"))
        code_suffix = secrets.token_hex(3).upper()
        checkout_code = f"CRDPAY-{event.code.replace('EVT-', '')}-{code_suffix}"
        expires_at = datetime.now(UTC) + timedelta(minutes=CHECKOUT_TTL_MINUTES)

        checkout = EventCheckoutSession(
            checkout_code=checkout_code,
            event_id=event.id,
            tier_id=tier.id,
            quantity=data.quantity,
            attendee_name=data.attendee_name.strip(),
            buyer_contact=data.buyer_contact.strip(),
            amount_ngn=amount,
            currency="NGN",
            payment_account_number=payment_acct,
            status="PENDING",
            expires_at=expires_at,
        )
        session.add(checkout)
        session.flush()
        return PublicCheckoutSessionResponse(
            checkout_code=checkout.checkout_code,
            event_code=event.code,
            event_title=event.title,
            tier_name=tier.name,
            quantity=checkout.quantity,
            attendee_name=checkout.attendee_name,
            buyer_contact=checkout.buyer_contact,
            amount=format(checkout.amount_ngn, ".2f"),
            bank_name="Credify Checkout Bank",
            account_number=checkout.payment_account_number,
            account_name=f"Credify Events - {event.title[:28]}",
            status=checkout.status,
            expires_at=checkout.expires_at,
        )


def confirm_public_checkout(
    session: Session,
    checkout_code: str,
    adapter: CoreBankingAdapter,
    settings: Settings,
) -> PublicCheckoutConfirmResponse:
    """Verify web checkout payment, credit the event sub-wallet, and issue QR passes."""
    if not settings.demo_sandbox_enabled or settings.environment != "development":
        raise ApplicationError("sandbox_disabled", "Public checkout is not enabled.", 503)

    cleaned = checkout_code.strip().upper()
    with session.begin():
        checkout = session.scalar(
            select(EventCheckoutSession)
            .where(EventCheckoutSession.checkout_code == cleaned)
            .with_for_update()
        )
        if checkout is None:
            raise ApplicationError("checkout_not_found", "Payment session not found.", 404)
        event = session.scalar(select(Event).where(Event.id == checkout.event_id).with_for_update())
        tier = session.scalar(
            select(EventTicketTier).where(EventTicketTier.id == checkout.tier_id).with_for_update()
        )
        if event is None or tier is None:
            raise ApplicationError("event_not_found", "Event not found.", 404)

        if checkout.status == "CONFIRMED":
            tickets = list(
                session.scalars(
                    select(EventTicket)
                    .where(EventTicket.checkout_session_id == checkout.id)
                    .order_by(EventTicket.ticket_index.asc())
                ).all()
            )
            return PublicCheckoutConfirmResponse(
                checkout_code=checkout.checkout_code,
                status="CONFIRMED",
                amount=format(checkout.amount_ngn, ".2f"),
                event_title=event.title,
                event_code=event.code,
                tickets=[_ticket_response(t, event, tier) for t in tickets],
            )

        now = datetime.now(UTC)
        exp = checkout.expires_at
        if exp.tzinfo is None:
            exp = exp.replace(tzinfo=UTC)
        if now >= exp or _is_expired(event, now):
            checkout.status = "EXPIRED"
            raise ApplicationError(
                "checkout_expired",
                "This payment window has expired. Please start a fresh checkout.",
                409,
            )

        remaining = tier.quantity_total - tier.quantity_sold
        if checkout.quantity > remaining:
            raise ApplicationError(
                "tickets_sold_out",
                f"Only {remaining} ticket(s) left in {tier.name}.",
                409,
            )

        target_core_account_id = event.subwallet_core_account_id
        if target_core_account_id is None:
            org_ref = _require_ready_reference(session, event.organizer_user_id)
            target_core_account_id = org_ref.account_id

        amount = checkout.amount_ngn
        checkout_id = checkout.id
        event_id = event.id
        tier_id = tier.id

    core_tx_id: int | None = None
    if amount > Decimal("0.00"):
        today = business_day(datetime.now(UTC))
        try:
            core_tx_id = adapter.deposit(
                account_id=target_core_account_id,
                amount=amount,
                on_date=today,
                operation_key=checkout_id,
                payment_type_id=settings.fineract_payment_type_id,
            )
        except CoreBankingError:
            raise ApplicationError(
                "payment_verification_unavailable",
                "Could not verify and settle payment right now. Please retry.",
                503,
            ) from None

    with session.begin():
        checkout = session.scalar(
            select(EventCheckoutSession)
            .where(EventCheckoutSession.id == checkout_id)
            .with_for_update()
        )
        event = session.scalar(select(Event).where(Event.id == event_id).with_for_update())
        tier = session.scalar(
            select(EventTicketTier).where(EventTicketTier.id == tier_id).with_for_update()
        )
        if checkout is None or event is None or tier is None:
            raise ApplicationError("checkout_not_found", "Payment session not found.", 404)

        if checkout.status == "CONFIRMED":
            tickets = list(
                session.scalars(
                    select(EventTicket)
                    .where(EventTicket.checkout_session_id == checkout.id)
                    .order_by(EventTicket.ticket_index.asc())
                ).all()
            )
            return PublicCheckoutConfirmResponse(
                checkout_code=checkout.checkout_code,
                status="CONFIRMED",
                amount=format(checkout.amount_ngn, ".2f"),
                event_title=event.title,
                event_code=event.code,
                tickets=[_ticket_response(t, event, tier) for t in tickets],
            )

        tier.quantity_sold += checkout.quantity
        checkout.status = "CONFIRMED"
        checkout.core_transaction_id = core_tx_id
        checkout.confirmed_at = datetime.now(UTC)

        key_hash = hashlib.sha256(str(checkout.id).encode("ascii")).hexdigest()
        unit_price = tier.price_ngn
        created: list[EventTicket] = []
        for idx in range(checkout.quantity):
            code = f"CRDTKT-{secrets.token_hex(4).upper()}"
            ticket = EventTicket(
                event_id=event.id,
                tier_id=tier.id,
                buyer_user_id=None,
                buyer_contact=checkout.buyer_contact,
                checkout_session_id=checkout.id,
                attendee_name=checkout.attendee_name,
                ticket_code=code,
                amount_ngn=unit_price,
                currency="NGN",
                status="VALID",
                core_detail_id=core_tx_id,
                idempotency_key_hash=key_hash,
                ticket_index=idx,
            )
            session.add(ticket)
            created.append(ticket)
        session.flush()
        session.add(
            OutboxEvent(
                event_type="event.web_checkout_confirmed",
                aggregate_type="event",
                aggregate_id=event.id,
                topic="credify.event.events",
                payload={
                    "event_id": str(event.id),
                    "checkout_code": checkout.checkout_code,
                    "quantity": checkout.quantity,
                    "amount": format(checkout.amount_ngn, ".2f"),
                },
            )
        )
        return PublicCheckoutConfirmResponse(
            checkout_code=checkout.checkout_code,
            status="CONFIRMED",
            amount=format(checkout.amount_ngn, ".2f"),
            event_title=event.title,
            event_code=event.code,
            tickets=[_ticket_response(t, event, tier) for t in created],
        )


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
    subwallet_balance: Decimal | None,
    total_withdrawn: Decimal | None,
    public_base_url: str,
) -> EventResponse:
    is_org = event.organizer_user_id == viewer_id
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
        expiry_option=event.expiry_option,
        expires_at=_event_expires_at(event),
        is_expired=_is_expired(event),
        status=event.status,
        share_url=_share_urls(public_base_url, event.code),
        total_capacity=sum(t.quantity_total for t in tiers),
        total_sold=sum(t.quantity_sold for t in tiers),
        total_revenue=format(revenue, ".2f") if revenue is not None else None,
        subwallet_account_number=event.subwallet_account_number if is_org else None,
        subwallet_balance=format(subwallet_balance, ".2f")
        if subwallet_balance is not None
        else None,
        total_withdrawn=format(total_withdrawn, ".2f") if total_withdrawn is not None else None,
        is_organizer=is_org,
        tiers=[
            EventTierResponse(
                id=t.id,
                name=t.name,
                description=t.description,
                price=format(t.price_ngn, ".2f"),
                quantity_total=t.quantity_total,
                quantity_sold=t.quantity_sold,
                quantity_remaining=max(0, t.quantity_total - t.quantity_sold),
                share_url=_share_urls(public_base_url, event.code, t.id),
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
