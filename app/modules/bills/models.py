from datetime import datetime
from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Numeric,
    String,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base
from app.modules.identity.models import User

BILL_CATEGORIES = ("electricity", "education", "airtime", "data")


class BillPayment(Base):
    """Durable receipt for a Fineract-debited demo utility, exam, airtime or data purchase."""

    __tablename__ = "bill_payments"
    __table_args__ = (
        UniqueConstraint("user_id", "idempotency_key_hash", name="uq_bill_payments_idempotency"),
        CheckConstraint(
            "category IN ('electricity', 'education', 'airtime', 'data')",
            name="valid_bill_category",
        ),
        CheckConstraint("amount > 0", name="positive_bill_amount"),
        CheckConstraint("currency = 'NGN'", name="bill_currency_ngn"),
        CheckConstraint("status IN ('SUCCEEDED')", name="valid_bill_status"),
        Index("ix_bill_payments_user_created", "user_id", "created_at"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    user_id: Mapped[UUID] = mapped_column(ForeignKey(User.id, ondelete="CASCADE"))
    category: Mapped[str] = mapped_column(String(20))
    provider_code: Mapped[str] = mapped_column(String(32))
    provider_name: Mapped[str] = mapped_column(String(80))
    product_code: Mapped[str] = mapped_column(String(48))
    product_name: Mapped[str] = mapped_column(String(100))
    recipient_ref: Mapped[str] = mapped_column(String(64))
    recipient_name: Mapped[str | None] = mapped_column(String(120))
    amount: Mapped[Decimal] = mapped_column(Numeric(18, 2))
    currency: Mapped[str] = mapped_column(String(3), default="NGN", server_default="NGN")
    status: Mapped[str] = mapped_column(String(20), default="SUCCEEDED", server_default="SUCCEEDED")
    token_or_pin: Mapped[str | None] = mapped_column(String(64))
    serial_number: Mapped[str | None] = mapped_column(String(64))
    units: Mapped[str | None] = mapped_column(String(32))
    reference: Mapped[str] = mapped_column(String(40), unique=True)
    core_transaction_id: Mapped[int]
    idempotency_key_hash: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
