from datetime import date, datetime
from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy import CheckConstraint, Date, DateTime, ForeignKey, Index, Numeric, String, func
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base
from app.modules.identity.models import User


class TierAssignmentAudit(Base):
    __tablename__ = "tier_assignment_audit"
    __table_args__ = (
        CheckConstraint("before_tier BETWEEN 0 AND 3", name="valid_before_tier"),
        CheckConstraint("after_tier BETWEEN 0 AND 3", name="valid_after_tier"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    user_id: Mapped[UUID] = mapped_column(ForeignKey(User.id, ondelete="CASCADE"), index=True)
    before_tier: Mapped[int]
    after_tier: Mapped[int]
    policy_digest: Mapped[str] = mapped_column(String(64))
    occurred_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class LimitReservation(Base):
    """Workflow capacity only, never a financial account or balance ledger."""

    __tablename__ = "limit_reservations"
    __table_args__ = (
        CheckConstraint("amount > 0 AND amount <= 9999999999999999.99", name="positive_amount"),
        CheckConstraint("currency = 'NGN'", name="ngn_only"),
        CheckConstraint("tier BETWEEN 1 AND 3", name="valid_tier"),
        CheckConstraint(
            "state IN ('RESERVED', 'UNKNOWN', 'COMMITTED', 'RELEASED')", name="valid_state"
        ),
        CheckConstraint(
            "(state IN ('RESERVED', 'UNKNOWN') AND resolved_on IS NULL) OR "
            "(state IN ('COMMITTED', 'RELEASED') AND resolved_on IS NOT NULL)",
            name="consistent_resolution",
        ),
        Index("ix_limit_reservations_user_day", "user_id", "reserved_on"),
    )

    workflow_id: Mapped[UUID] = mapped_column(primary_key=True)
    user_id: Mapped[UUID] = mapped_column(ForeignKey(User.id, ondelete="CASCADE"))
    amount: Mapped[Decimal] = mapped_column(Numeric(18, 2))
    currency: Mapped[str] = mapped_column(String(3))
    tier: Mapped[int]
    policy_digest: Mapped[str] = mapped_column(String(64))
    reserved_on: Mapped[date] = mapped_column(Date)
    state: Mapped[str] = mapped_column(String(10))
    resolved_on: Mapped[date | None] = mapped_column(Date)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
