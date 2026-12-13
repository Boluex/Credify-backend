from datetime import datetime, time
from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Integer,
    Numeric,
    String,
    Time,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base


class ShieldSettings(Base):
    __tablename__ = "shield_settings"
    __table_args__ = (CheckConstraint("revision >= 1", name="positive_revision"),)

    user_id: Mapped[UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    night_guard_enabled: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false"
    )
    night_start_local: Mapped[time | None] = mapped_column(Time(timezone=False))
    night_end_local: Mapped[time | None] = mapped_column(Time(timezone=False))
    large_transaction_enabled: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false"
    )
    large_threshold_ngn: Mapped[Decimal | None] = mapped_column(Numeric(18, 2))
    double_check_enabled: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false"
    )
    location_guard_enabled: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false"
    )
    scam_alert_enabled: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    adaptive_enabled: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    revision: Mapped[int] = mapped_column(Integer, default=1, server_default="1")
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ShieldChallenge(Base):
    """Transfer-bound assessment and detail confirmation; never a payment grant."""

    __tablename__ = "shield_challenges"
    __table_args__ = (
        CheckConstraint(
            "status IN ('PENDING', 'CONFIRMED', 'INVALIDATED', 'EXPIRED')",
            name="valid_status",
        ),
        CheckConstraint("decision = 'VERIFICATION_UNAVAILABLE'", name="valid_decision"),
        CheckConstraint("currency = 'NGN'", name="ngn_only"),
        CheckConstraint("amount > 0", name="positive_amount"),
        CheckConstraint("length(transfer_digest) = 64", name="valid_transfer_digest"),
        CheckConstraint("length(settings_digest) = 64", name="valid_settings_digest"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    workflow_id: Mapped[UUID] = mapped_column(
        ForeignKey("transfer_workflows.id", ondelete="CASCADE"), index=True
    )
    owner_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    recipient_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    beneficiary_id: Mapped[UUID] = mapped_column(nullable=False)
    amount: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    transfer_digest: Mapped[str] = mapped_column(String(64), nullable=False)
    settings_digest: Mapped[str] = mapped_column(String(64), nullable=False)
    policy_version: Mapped[str] = mapped_column(String(32), nullable=False)
    signals: Mapped[list[dict]] = mapped_column(JSONB, nullable=False)
    decision: Mapped[str] = mapped_column(
        String(32), default="VERIFICATION_UNAVAILABLE", server_default="VERIFICATION_UNAVAILABLE"
    )
    status: Mapped[str] = mapped_column(String(16), default="PENDING", server_default="PENDING")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
