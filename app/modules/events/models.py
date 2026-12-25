from datetime import datetime
from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base
from app.modules.identity.models import User


class Event(Base):
    """Organizer-created event with fixed expiry, dedicated sub-wallet, and tiered tickets."""

    __tablename__ = "events"
    __table_args__ = (
        CheckConstraint("expected_attendance >= 1", name="positive_expected_attendance"),
        CheckConstraint("status IN ('PUBLISHED', 'CANCELLED')", name="valid_event_status"),
        CheckConstraint(
            "expiry_option IN ('2_weeks', '3_weeks', '1_month', '2_months')",
            name="valid_event_expiry_option",
        ),
        Index("ix_events_organizer_created", "organizer_user_id", "created_at"),
        Index("ix_events_starts_at", "starts_at"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    organizer_user_id: Mapped[UUID] = mapped_column(ForeignKey(User.id, ondelete="CASCADE"))
    code: Mapped[str] = mapped_column(String(16), unique=True)
    title: Mapped[str] = mapped_column(String(120))
    description: Mapped[str] = mapped_column(Text)
    venue: Mapped[str] = mapped_column(String(160))
    category: Mapped[str] = mapped_column(String(32), default="General", server_default="General")
    starts_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    expected_attendance: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(20), default="PUBLISHED", server_default="PUBLISHED")
    expiry_option: Mapped[str] = mapped_column(
        String(16), default="1_month", server_default="1_month"
    )
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    subwallet_core_account_id: Mapped[int | None] = mapped_column(BigInteger, unique=True)
    subwallet_account_number: Mapped[str | None] = mapped_column(String(10), unique=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class EventTicketTier(Base):
    """Ticket tier such as Regular, Premium or Exclusive with live seat inventory."""

    __tablename__ = "event_ticket_tiers"
    __table_args__ = (
        CheckConstraint("price_ngn >= 0", name="nonnegative_tier_price"),
        CheckConstraint("quantity_total >= 1", name="positive_tier_quantity"),
        CheckConstraint(
            "quantity_sold >= 0 AND quantity_sold <= quantity_total",
            name="valid_tier_quantity_sold",
        ),
        Index("ix_event_tiers_event_sort", "event_id", "sort_order"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    event_id: Mapped[UUID] = mapped_column(ForeignKey("events.id", ondelete="CASCADE"))
    name: Mapped[str] = mapped_column(String(48))
    description: Mapped[str] = mapped_column(String(200), default="", server_default="")
    price_ngn: Mapped[Decimal] = mapped_column(Numeric(18, 2))
    quantity_total: Mapped[int] = mapped_column(Integer)
    quantity_sold: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    sort_order: Mapped[int] = mapped_column(Integer, default=0, server_default="0")


class EventCheckoutSession(Base):
    """Public web checkout payment session tied to an event, tier, and unique payment code."""

    __tablename__ = "event_checkout_sessions"
    __table_args__ = (
        CheckConstraint("quantity >= 1 AND quantity <= 10", name="valid_checkout_quantity"),
        CheckConstraint("amount_ngn >= 0", name="nonnegative_checkout_amount"),
        CheckConstraint(
            "status IN ('PENDING', 'CONFIRMED', 'EXPIRED')", name="valid_checkout_status"
        ),
        Index("ix_event_checkout_event_created", "event_id", "created_at"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    checkout_code: Mapped[str] = mapped_column(String(32), unique=True)
    event_id: Mapped[UUID] = mapped_column(ForeignKey("events.id", ondelete="CASCADE"))
    tier_id: Mapped[UUID] = mapped_column(ForeignKey("event_ticket_tiers.id", ondelete="CASCADE"))
    quantity: Mapped[int] = mapped_column(Integer)
    attendee_name: Mapped[str] = mapped_column(String(120))
    buyer_contact: Mapped[str] = mapped_column(String(120))
    amount_ngn: Mapped[Decimal] = mapped_column(Numeric(18, 2))
    currency: Mapped[str] = mapped_column(String(3), default="NGN", server_default="NGN")
    payment_account_number: Mapped[str] = mapped_column(String(10))
    status: Mapped[str] = mapped_column(String(20), default="PENDING", server_default="PENDING")
    core_transaction_id: Mapped[int | None] = mapped_column(BigInteger)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class EventTicket(Base):
    """Issued event pass backed by a Fineract settlement into the event sub-wallet."""

    __tablename__ = "event_tickets"
    __table_args__ = (
        UniqueConstraint(
            "buyer_user_id",
            "idempotency_key_hash",
            "ticket_index",
            name="uq_event_tickets_idempotency_index",
        ),
        UniqueConstraint(
            "checkout_session_id",
            "ticket_index",
            name="uq_event_tickets_checkout_index",
        ),
        CheckConstraint("amount_ngn >= 0", name="nonnegative_ticket_amount"),
        CheckConstraint("ticket_index >= 0", name="nonnegative_ticket_index"),
        CheckConstraint("status IN ('VALID', 'CHECKED_IN')", name="valid_ticket_status"),
        Index("ix_event_tickets_buyer_created", "buyer_user_id", "created_at"),
        Index("ix_event_tickets_event", "event_id"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    event_id: Mapped[UUID] = mapped_column(ForeignKey("events.id", ondelete="CASCADE"))
    tier_id: Mapped[UUID] = mapped_column(ForeignKey("event_ticket_tiers.id", ondelete="CASCADE"))
    buyer_user_id: Mapped[UUID | None] = mapped_column(ForeignKey(User.id, ondelete="CASCADE"))
    buyer_contact: Mapped[str | None] = mapped_column(String(120))
    checkout_session_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("event_checkout_sessions.id", ondelete="SET NULL")
    )
    attendee_name: Mapped[str] = mapped_column(String(120))
    ticket_code: Mapped[str] = mapped_column(String(40), unique=True)
    amount_ngn: Mapped[Decimal] = mapped_column(Numeric(18, 2))
    currency: Mapped[str] = mapped_column(String(3), default="NGN", server_default="NGN")
    status: Mapped[str] = mapped_column(String(20), default="VALID", server_default="VALID")
    core_detail_id: Mapped[int | None]
    idempotency_key_hash: Mapped[str] = mapped_column(String(64))
    ticket_index: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    checked_in_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class EventWithdrawal(Base):
    """Durable record of an organizer withdrawal from an event sub-wallet to their main wallet."""

    __tablename__ = "event_withdrawals"
    __table_args__ = (
        UniqueConstraint(
            "event_id",
            "idempotency_key_hash",
            name="uq_event_withdrawals_event_idempotency",
        ),
        CheckConstraint("amount_ngn > 0", name="positive_event_withdrawal_amount"),
        Index("ix_event_withdrawals_organizer_created", "organizer_user_id", "created_at"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    event_id: Mapped[UUID] = mapped_column(ForeignKey("events.id", ondelete="CASCADE"))
    organizer_user_id: Mapped[UUID] = mapped_column(ForeignKey(User.id, ondelete="CASCADE"))
    amount_ngn: Mapped[Decimal] = mapped_column(Numeric(18, 2))
    currency: Mapped[str] = mapped_column(String(3), default="NGN", server_default="NGN")
    reference: Mapped[str] = mapped_column(String(40), unique=True)
    core_detail_id: Mapped[int] = mapped_column(BigInteger)
    idempotency_key_hash: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
