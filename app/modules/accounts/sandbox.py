"""Local development sandbox flows for wallet provisioning, demo funding, lookup and activity."""

import hashlib
import re
from datetime import UTC, datetime
from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.errors import ApplicationError
from app.core.tier_policy import business_day, ngn_amount
from app.database.models import OutboxEvent
from app.integrations.fineract.adapter import CoreBankingAdapter
from app.integrations.fineract.errors import CoreBankingError
from app.modules.accounts.models import CoreAccountMapping, CoreOnboarding, WalletFunding
from app.modules.accounts.onboarding import advance_onboarding, begin_onboarding
from app.modules.accounts.schemas import (
    AccountLookupResponse,
    ActivityFeedResponse,
    ActivityItem,
    DemoFundResponse,
    SavedBeneficiaryDirectoryItem,
    WalletResponse,
)
from app.modules.accounts.views import get_primary_wallet
from app.modules.beneficiaries.models import Beneficiary
from app.modules.bills.models import BillPayment
from app.modules.events.models import Event, EventTicket, EventTicketTier, EventWithdrawal
from app.modules.identity.authorization import lock_authorized_actor
from app.modules.identity.models import User
from app.modules.identity.schemas import normalize_contact
from app.modules.identity.service import AuthenticatedUser
from app.modules.tiers.eligibility import current_rule
from app.modules.transfers.models import TransferWorkflow

MAX_DEMO_FUND_AMOUNT = Decimal("1000000.00")


def format_account_number(core_account_id: int) -> str:
    """Derive a clean, unique 10-digit Nigerian-style Credify demo account number."""
    return f"81{core_account_id:08d}"


def _split_name(full_name: str) -> tuple[str, str]:
    parts = [part for part in full_name.strip().split() if part]
    if not parts:
        return "Credify", "Customer"
    if len(parts) == 1:
        return parts[0][:50], "Customer"
    return parts[0][:50], " ".join(parts[1:])[:50]


def provision_primary_wallet(
    session: Session,
    authenticated: AuthenticatedUser,
    adapter: CoreBankingAdapter,
    settings: Settings,
) -> WalletResponse:
    """Provision and activate the authenticated customer's Fineract NGN wallet in sandbox mode."""
    if not settings.demo_sandbox_enabled or settings.environment != "development":
        raise ApplicationError("sandbox_disabled", "Wallet provisioning is not enabled.", 503)

    with session.begin():
        actor = lock_authorized_actor(session, authenticated)
        if actor.role != "customer":
            raise ApplicationError("forbidden", "Customer access is required.", 403)
        full_name = actor.full_name
        existing_onboarding = session.get(CoreOnboarding, actor.id, populate_existing=True)
        existing_mapping = session.scalar(
            select(CoreAccountMapping).where(
                CoreAccountMapping.user_id == actor.id,
                CoreAccountMapping.purpose == "primary_wallet",
            )
        )
        if (
            existing_onboarding is not None
            and existing_onboarding.state == "READY"
            and existing_mapping is not None
        ):
            if existing_mapping.account_number is None:
                existing_mapping.account_number = format_account_number(
                    existing_mapping.core_account_id
                )
            already_ready = True
        else:
            already_ready = False

    if already_ready:
        return get_primary_wallet(session, authenticated.user.id, adapter)

    today = business_day(datetime.now(UTC))
    row = begin_onboarding(
        session,
        authenticated.user.id,
        policy=settings.demo_tier_policy,
        tenant="default",
        office_id=settings.fineract_office_id,
        product_id=settings.fineract_product_id,
        submitted_on=today,
    )
    first_name, last_name = _split_name(full_name)
    for _ in range(5):
        if row is None or row.state == "READY":
            break
        if row.state in {
            "MANUAL_REVIEW",
            "CLIENT_UNKNOWN",
            "ACCOUNT_UNKNOWN",
            "ACCOUNT_APPROVAL_UNKNOWN",
            "ACCOUNT_ACTIVATION_UNKNOWN",
        }:
            raise ApplicationError(
                "onboarding_unavailable",
                "Wallet provisioning needs review. Try again shortly.",
                503,
            )
        row = advance_onboarding(
            session,
            authenticated.user.id,
            adapter=adapter,
            policy=settings.demo_tier_policy,
            first_name=first_name,
            last_name=last_name,
        )

    if row is None or row.state != "READY":
        raise ApplicationError(
            "onboarding_unavailable", "Could not finish activating your wallet.", 503
        )

    with session.begin():
        mapping = session.scalar(
            select(CoreAccountMapping)
            .where(
                CoreAccountMapping.user_id == authenticated.user.id,
                CoreAccountMapping.purpose == "primary_wallet",
            )
            .with_for_update()
        )
        if mapping is None:
            raise ApplicationError("account_not_found", "Primary account not found.", 404)
        if mapping.account_number is None:
            mapping.account_number = format_account_number(mapping.core_account_id)

    return get_primary_wallet(session, authenticated.user.id, adapter)


def demo_fund_wallet(
    session: Session,
    authenticated: AuthenticatedUser,
    raw_amount: str,
    idempotency_key: UUID,
    adapter: CoreBankingAdapter,
    settings: Settings,
) -> DemoFundResponse:
    """Credit synthetic demo NGN directly into the user's Fineract savings account."""
    if not settings.demo_sandbox_enabled or settings.environment != "development":
        raise ApplicationError("sandbox_disabled", "Demo funding is not enabled.", 503)
    try:
        amount = ngn_amount(raw_amount)
    except (ValueError, ArithmeticError):
        raise ApplicationError(
            "invalid_amount", "Use a positive two-decimal NGN amount.", 422
        ) from None
    if amount > MAX_DEMO_FUND_AMOUNT:
        raise ApplicationError(
            "funding_limit_exceeded",
            f"Demo top-ups are capped at NGN {format(MAX_DEMO_FUND_AMOUNT, '.2f')}.",
            422,
        )

    key_hash = hashlib.sha256(str(idempotency_key).encode("ascii")).hexdigest()
    with session.begin():
        actor = lock_authorized_actor(session, authenticated)
        existing = session.scalar(
            select(WalletFunding).where(
                WalletFunding.user_id == actor.id,
                WalletFunding.idempotency_key_hash == key_hash,
            )
        )
        mapping = session.scalar(
            select(CoreAccountMapping).where(
                CoreAccountMapping.user_id == actor.id,
                CoreAccountMapping.purpose == "primary_wallet",
            )
        )
        onboarding = session.get(CoreOnboarding, actor.id)
        if existing is not None:
            existing_data = (
                existing.id,
                existing.reference,
                format(existing.amount, ".2f"),
                existing.created_at,
                mapping.account_number if mapping else None,
            )
        else:
            existing_data = None
            if onboarding is None or onboarding.state != "READY" or mapping is None:
                raise ApplicationError(
                    "account_not_ready", "Activate your wallet before funding.", 409
                )
            core_account_id = mapping.core_account_id
            account_number = mapping.account_number

    if existing_data is not None:
        wallet = get_primary_wallet(session, authenticated.user.id, adapter)
        return DemoFundResponse(
            id=existing_data[0],
            reference=existing_data[1],
            amount=existing_data[2],
            currency="NGN",
            balance=wallet.balance,
            account_number=existing_data[4],
            created_at=existing_data[3],
        )

    today = business_day(datetime.now(UTC))
    try:
        tx_id = adapter.deposit(
            account_id=core_account_id,
            amount=amount,
            on_date=today,
            operation_key=idempotency_key,
            payment_type_id=settings.fineract_payment_type_id,
        )
    except CoreBankingError:
        raise ApplicationError(
            "funding_unavailable", "Could not complete demo wallet funding.", 503
        ) from None

    reference = f"CRD-FND-{uuid4().hex[:10].upper()}"
    with session.begin():
        funding = WalletFunding(
            user_id=authenticated.user.id,
            amount=amount,
            currency="NGN",
            reference=reference,
            core_transaction_id=tx_id,
            idempotency_key_hash=key_hash,
        )
        session.add(funding)
        session.flush()
        session.add(
            OutboxEvent(
                event_type="account.demo_funded",
                aggregate_type="user",
                aggregate_id=authenticated.user.id,
                topic="credify.account.events",
                payload={"funding_id": str(funding.id), "amount": format(amount, ".2f")},
            )
        )
        created_id = funding.id
        created_at = funding.created_at

    wallet = get_primary_wallet(session, authenticated.user.id, adapter)
    return DemoFundResponse(
        id=created_id,
        reference=reference,
        amount=format(amount, ".2f"),
        currency="NGN",
        balance=wallet.balance,
        account_number=account_number,
        created_at=created_at,
    )


def lookup_recipient_account(
    session: Session,
    authenticated: AuthenticatedUser,
    query: str,
    settings: Settings,
) -> AccountLookupResponse:
    """Resolve an active Credify recipient by 10-digit account number, email, or phone."""
    if not settings.demo_sandbox_enabled or settings.environment != "development":
        raise ApplicationError("sandbox_disabled", "Account lookup is not enabled.", 503)

    cleaned = query.strip()
    if not cleaned:
        raise ApplicationError(
            "invalid_lookup", "Enter a 10-digit account number, email, or phone.", 422
        )

    with session.begin():
        actor = lock_authorized_actor(session, authenticated)
        if actor.role != "customer":
            raise ApplicationError("forbidden", "Customer access is required.", 403)
        target_user: User | None = None
        target_mapping: CoreAccountMapping | None = None

        if re.fullmatch(r"\d{10}", cleaned):
            target_mapping = session.scalar(
                select(CoreAccountMapping).where(CoreAccountMapping.account_number == cleaned)
            )
            if target_mapping is not None:
                target_user = session.get(User, target_mapping.user_id)
        else:
            try:
                normalized = normalize_contact(cleaned)
            except ValueError:
                raise ApplicationError(
                    "invalid_lookup", "Enter a valid 10-digit account number, email, or phone.", 422
                ) from None
            target_user = session.scalar(select(User).where(User.contact == normalized))
            if target_user is not None:
                target_mapping = session.scalar(
                    select(CoreAccountMapping).where(
                        CoreAccountMapping.user_id == target_user.id,
                        CoreAccountMapping.purpose == "primary_wallet",
                    )
                )

        if (
            target_user is None
            or target_mapping is None
            or target_user.id == actor.id
            or target_user.role != "customer"
            or not target_user.is_active
            or target_user.is_locked
        ):
            raise ApplicationError("recipient_not_found", "No active Credify account matched.", 404)

        onboarding = session.get(CoreOnboarding, target_user.id)
        if onboarding is None or onboarding.state != "READY":
            raise ApplicationError("recipient_not_found", "No active Credify account matched.", 404)
        if current_rule(session, target_user, settings.demo_tier_policy) is None:
            raise ApplicationError("recipient_not_found", "No active Credify account matched.", 404)
        if target_mapping.account_number is None:
            target_mapping.account_number = format_account_number(target_mapping.core_account_id)

        return AccountLookupResponse(
            user_id=target_user.id,
            full_name=target_user.full_name,
            account_number=target_mapping.account_number,
        )


def list_beneficiaries_directory(
    session: Session,
    owner_id: UUID,
    settings: Settings,
    *,
    limit: int = 50,
) -> list[SavedBeneficiaryDirectoryItem]:
    """Return owner's saved beneficiaries enriched with names and 10-digit account numbers."""
    if not settings.demo_sandbox_enabled or settings.environment != "development":
        raise ApplicationError("sandbox_disabled", "Beneficiary directory is not enabled.", 503)
    rows = session.scalars(
        select(Beneficiary)
        .where(Beneficiary.owner_user_id == owner_id)
        .order_by(Beneficiary.created_at.desc())
        .limit(limit)
    ).all()
    if not rows:
        return []
    recipient_ids = [row.recipient_user_id for row in rows]
    users_by_id = {
        u.id: u for u in session.scalars(select(User).where(User.id.in_(recipient_ids))).all()
    }
    accounts_by_user = {
        m.user_id: m.account_number or format_account_number(m.core_account_id)
        for m in session.scalars(
            select(CoreAccountMapping).where(
                CoreAccountMapping.user_id.in_(recipient_ids),
                CoreAccountMapping.purpose == "primary_wallet",
            )
        ).all()
    }
    return [
        SavedBeneficiaryDirectoryItem(
            id=row.id,
            recipient_user_id=row.recipient_user_id,
            full_name=users_by_id[row.recipient_user_id].full_name
            if row.recipient_user_id in users_by_id
            else "Credify User",
            account_number=accounts_by_user.get(row.recipient_user_id),
            created_at=row.created_at,
        )
        for row in rows
    ]


def list_unified_activity(
    session: Session,
    owner_id: UUID,
    *,
    limit: int = 50,
) -> ActivityFeedResponse:
    """Aggregate transfers (sent + received), fundings, bill payments, and event tickets."""
    items: list[ActivityItem] = []

    transfers = session.scalars(
        select(TransferWorkflow)
        .where(
            or_(
                TransferWorkflow.sender_user_id == owner_id,
                (TransferWorkflow.recipient_user_id == owner_id)
                & (TransferWorkflow.state == "SUCCEEDED"),
            )
        )
        .order_by(TransferWorkflow.created_at.desc())
        .limit(limit)
    ).all()

    counterparty_ids = {
        row.recipient_user_id if row.sender_user_id == owner_id else row.sender_user_id
        for row in transfers
    }
    users_by_id = (
        {u.id: u for u in session.scalars(select(User).where(User.id.in_(counterparty_ids))).all()}
        if counterparty_ids
        else {}
    )
    accounts_by_user = (
        {
            m.user_id: m.account_number
            for m in session.scalars(
                select(CoreAccountMapping).where(CoreAccountMapping.user_id.in_(counterparty_ids))
            ).all()
        }
        if counterparty_ids
        else {}
    )

    for row in transfers:
        outgoing = row.sender_user_id == owner_id
        other_id = row.recipient_user_id if outgoing else row.sender_user_id
        other_user = users_by_id.get(other_id)
        other_name = other_user.full_name if other_user else "Credify user"
        other_acct = accounts_by_user.get(other_id)
        items.append(
            ActivityItem(
                id=f"transfer:{row.id}",
                kind="transfer",
                direction="outgoing" if outgoing else "incoming",
                title=f"Transfer to {other_name}" if outgoing else f"Received from {other_name}",
                subtitle=(f"Account {other_acct}" if other_acct else "Credify internal transfer"),
                amount=format(row.amount, ".2f"),
                currency="NGN",
                status=row.state,
                reference=str(row.id)[:12].upper(),
                created_at=row.completed_at or row.created_at,
                metadata={
                    "workflow_id": str(row.id),
                    "counterparty_name": other_name,
                    "counterparty_account": other_acct,
                },
            )
        )

    fundings = session.scalars(
        select(WalletFunding)
        .where(WalletFunding.user_id == owner_id)
        .order_by(WalletFunding.created_at.desc())
        .limit(limit)
    ).all()
    for f in fundings:
        items.append(
            ActivityItem(
                id=f"funding:{f.id}",
                kind="funding",
                direction="incoming",
                title="Wallet funded",
                subtitle="Credify wallet top-up",
                amount=format(f.amount, ".2f"),
                currency="NGN",
                status="SUCCEEDED",
                reference=f.reference,
                created_at=f.created_at,
                metadata={"reference": f.reference},
            )
        )

    bills = session.scalars(
        select(BillPayment)
        .where(BillPayment.user_id == owner_id)
        .order_by(BillPayment.created_at.desc())
        .limit(limit)
    ).all()
    for b in bills:
        items.append(
            ActivityItem(
                id=f"bill:{b.id}",
                kind="bill",
                direction="outgoing",
                title=f"{b.provider_name} · {b.product_name}",
                subtitle=b.recipient_ref,
                amount=format(b.amount, ".2f"),
                currency="NGN",
                status=b.status,
                reference=b.reference,
                created_at=b.created_at,
                metadata={
                    "category": b.category,
                    "provider_name": b.provider_name,
                    "product_name": b.product_name,
                    "recipient_ref": b.recipient_ref,
                    "recipient_name": b.recipient_name,
                    "token_or_pin": b.token_or_pin,
                    "serial_number": b.serial_number,
                    "units": b.units,
                },
            )
        )

    tickets = session.execute(
        select(EventTicket, Event, EventTicketTier)
        .join(Event, EventTicket.event_id == Event.id)
        .join(EventTicketTier, EventTicket.tier_id == EventTicketTier.id)
        .where(
            or_(
                EventTicket.buyer_user_id == owner_id,
                (Event.organizer_user_id == owner_id) & (EventTicket.buyer_user_id != owner_id),
            )
        )
        .order_by(EventTicket.created_at.desc())
        .limit(limit)
    ).all()
    for ticket, event, tier in tickets:
        is_buyer = ticket.buyer_user_id == owner_id
        items.append(
            ActivityItem(
                id=f"ticket:{ticket.id}:{'buy' if is_buyer else 'sale'}",
                kind="ticket",
                direction="outgoing" if is_buyer else "incoming",
                title=(f"Ticket · {event.title}" if is_buyer else f"Ticket sale · {event.title}"),
                subtitle=f"{tier.name} · {ticket.attendee_name}",
                amount=format(ticket.amount_ngn, ".2f"),
                currency="NGN",
                status="SUCCEEDED",
                reference=ticket.ticket_code,
                created_at=ticket.created_at,
                metadata={
                    "event_id": str(event.id),
                    "event_title": event.title,
                    "tier_name": tier.name,
                    "ticket_code": ticket.ticket_code,
                    "ticket_status": ticket.status,
                    "attendee_name": ticket.attendee_name,
                },
            )
        )

    withdrawals = session.execute(
        select(EventWithdrawal, Event)
        .join(Event, EventWithdrawal.event_id == Event.id)
        .where(EventWithdrawal.organizer_user_id == owner_id)
        .order_by(EventWithdrawal.created_at.desc())
        .limit(limit)
    ).all()
    for withdrawal, event in withdrawals:
        items.append(
            ActivityItem(
                id=f"event_withdrawal:{withdrawal.id}",
                kind="ticket",
                direction="incoming",
                title=f"Event payout · {event.title}",
                subtitle="Withdrawn to main Credify wallet",
                amount=format(withdrawal.amount_ngn, ".2f"),
                currency="NGN",
                status="SUCCEEDED",
                reference=withdrawal.reference,
                created_at=withdrawal.created_at,
                metadata={
                    "event_id": str(event.id),
                    "event_title": event.title,
                    "reference": withdrawal.reference,
                },
            )
        )

    items.sort(key=lambda item: item.created_at, reverse=True)
    return ActivityFeedResponse(items=items[:limit])
