from datetime import date, datetime
from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy import (
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Numeric,
    String,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base
from app.modules.identity.models import User

ONBOARDING_STATES = (
    "NEW",
    "CLIENT_CREATING",
    "CLIENT_UNKNOWN",
    "CLIENT_MAPPED",
    "ACCOUNT_CREATING",
    "ACCOUNT_UNKNOWN",
    "ACCOUNT_PENDING_APPROVAL",
    "ACCOUNT_APPROVING",
    "ACCOUNT_APPROVAL_UNKNOWN",
    "ACCOUNT_ACTIVATING",
    "ACCOUNT_ACTIVATION_UNKNOWN",
    "READY",
    "MANUAL_REVIEW",
)


class CoreCustomerMapping(Base):
    """User ownership of the Fineract client, never credentials or balances."""

    __tablename__ = "core_customer_mappings"
    __table_args__ = (
        UniqueConstraint("user_id", "core_client_id", name="uq_core_customer_user_client"),
        UniqueConstraint("tenant", "core_client_id", name="uq_core_customer_tenant_client"),
        UniqueConstraint("tenant", "external_id", name="uq_core_customer_tenant_external"),
        UniqueConstraint(
            "tenant", "user_id", "core_client_id", name="uq_core_customer_tenant_owner_client"
        ),
        CheckConstraint("core_client_id > 0", name="positive_core_client_id"),
        CheckConstraint("office_id > 0", name="positive_office_id"),
    )

    user_id: Mapped[UUID] = mapped_column(ForeignKey(User.id, ondelete="CASCADE"), primary_key=True)
    tenant: Mapped[str] = mapped_column(String(50))
    core_client_id: Mapped[int]
    external_id: Mapped[UUID] = mapped_column(unique=True)
    office_id: Mapped[int]
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class CoreAccountMapping(Base):
    """Owned savings-account reference; the core remains the balance authority."""

    __tablename__ = "core_account_mappings"
    __table_args__ = (
        UniqueConstraint("tenant", "core_account_id", name="uq_core_account_tenant_account"),
        UniqueConstraint("tenant", "external_id", name="uq_core_account_tenant_external"),
        UniqueConstraint("user_id", "purpose", name="uq_core_account_user_purpose"),
        ForeignKeyConstraint(
            ["tenant", "user_id", "core_client_id"],
            [
                "core_customer_mappings.tenant",
                "core_customer_mappings.user_id",
                "core_customer_mappings.core_client_id",
            ],
            ondelete="CASCADE",
            name="fk_core_account_owned_client",
        ),
        CheckConstraint("core_account_id > 0", name="positive_core_account_id"),
        CheckConstraint("core_client_id > 0", name="positive_core_client_id"),
        CheckConstraint("product_id > 0", name="positive_product_id"),
        CheckConstraint("purpose IN ('primary_wallet')", name="valid_account_purpose"),
        CheckConstraint("currency = 'NGN'", name="demo_currency_ngn"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    user_id: Mapped[UUID]
    tenant: Mapped[str] = mapped_column(String(50))
    core_client_id: Mapped[int]
    core_account_id: Mapped[int]
    external_id: Mapped[UUID] = mapped_column(unique=True)
    product_id: Mapped[int]
    purpose: Mapped[str] = mapped_column(String(30), default="primary_wallet")
    currency: Mapped[str] = mapped_column(String(3), default="NGN", server_default="NGN")
    account_number: Mapped[str | None] = mapped_column(String(10), unique=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class CoreOnboarding(Base):
    """Durable request intent and recoverable lifecycle; no financial values."""

    __tablename__ = "core_onboarding"
    __table_args__ = (
        CheckConstraint(
            "state IN (" + ", ".join(repr(state) for state in ONBOARDING_STATES) + ")",
            name="valid_state",
        ),
        CheckConstraint("revision >= 1", name="positive_revision"),
        CheckConstraint("office_id > 0 AND product_id > 0", name="positive_configuration_ids"),
        UniqueConstraint("tenant", "client_external_id", name="uq_onboarding_client_external"),
        UniqueConstraint("tenant", "account_external_id", name="uq_onboarding_account_external"),
        UniqueConstraint("client_operation_key", name="uq_onboarding_client_operation"),
        UniqueConstraint("account_operation_key", name="uq_onboarding_account_operation"),
        UniqueConstraint("approve_operation_key", name="uq_onboarding_approve_operation"),
        UniqueConstraint("activate_operation_key", name="uq_onboarding_activate_operation"),
    )

    user_id: Mapped[UUID] = mapped_column(ForeignKey(User.id, ondelete="CASCADE"), primary_key=True)
    tenant: Mapped[str] = mapped_column(String(50))
    office_id: Mapped[int]
    product_id: Mapped[int]
    submitted_on: Mapped[date] = mapped_column(Date)
    client_external_id: Mapped[UUID] = mapped_column(default=uuid4)
    account_external_id: Mapped[UUID] = mapped_column(default=uuid4)
    client_operation_key: Mapped[UUID] = mapped_column(default=uuid4)
    account_operation_key: Mapped[UUID] = mapped_column(default=uuid4)
    approve_operation_key: Mapped[UUID] = mapped_column(default=uuid4)
    activate_operation_key: Mapped[UUID] = mapped_column(default=uuid4)
    state: Mapped[str] = mapped_column(String(32), default="NEW", server_default="NEW")
    revision: Mapped[int] = mapped_column(default=1, server_default="1")
    last_error_code: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class WalletFunding(Base):
    """Durable receipt of a local Fineract demo top-up; Fineract owns balances."""

    __tablename__ = "wallet_fundings"
    __table_args__ = (
        UniqueConstraint("user_id", "idempotency_key_hash", name="uq_wallet_fundings_idempotency"),
        CheckConstraint("amount > 0", name="positive_funding_amount"),
        CheckConstraint("currency = 'NGN'", name="funding_currency_ngn"),
        Index("ix_wallet_fundings_user_created", "user_id", "created_at"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    user_id: Mapped[UUID] = mapped_column(ForeignKey(User.id, ondelete="CASCADE"))
    amount: Mapped[Decimal] = mapped_column(Numeric(18, 2))
    currency: Mapped[str] = mapped_column(String(3), default="NGN", server_default="NGN")
    reference: Mapped[str] = mapped_column(String(40), unique=True)
    core_transaction_id: Mapped[int]
    idempotency_key_hash: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
