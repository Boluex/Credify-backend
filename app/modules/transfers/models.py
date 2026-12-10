from datetime import datetime
from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Numeric,
    String,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base
from app.modules.beneficiaries.models import Beneficiary
from app.modules.identity.models import User

TRANSFER_STATES = ("CREATED", "SUBMITTING", "OUTCOME_UNKNOWN", "SUCCEEDED", "REJECTED")


class TransferWorkflow(Base):
    """Durable transfer intent and execution record; Fineract owns ledger truth."""

    __tablename__ = "transfer_workflows"
    __table_args__ = (
        CheckConstraint(
            "state IN (" + ", ".join(repr(state) for state in TRANSFER_STATES) + ")",
            name="valid_state",
        ),
        CheckConstraint("amount > 0 AND amount <= 9999999999999999.99", name="positive_amount"),
        CheckConstraint("currency = 'NGN'", name="ngn_only"),
        CheckConstraint("length(idempotency_key_hash) = 64", name="valid_key_hash"),
        CheckConstraint("length(request_fingerprint) = 64", name="valid_fingerprint"),
        CheckConstraint("revision >= 1", name="positive_revision"),
        CheckConstraint(
            "(state = 'CREATED' AND core_request_snapshot IS NULL "
            "AND core_request_fingerprint IS NULL "
            "AND first_submitted_at IS NULL AND last_submitted_at IS NULL "
            "AND completed_at IS NULL AND core_detail_id IS NULL) "
            "OR (state <> 'CREATED' AND core_request_snapshot IS NOT NULL "
            "AND jsonb_typeof(core_request_snapshot) = 'object' "
            "AND length(core_request_fingerprint) = 64 "
            "AND first_submitted_at IS NOT NULL AND last_submitted_at IS NOT NULL)",
            name="consistent_dispatch_snapshot",
        ),
        CheckConstraint(
            "(state = 'SUBMITTING' AND lease_expires_at IS NOT NULL) "
            "OR (state <> 'SUBMITTING' AND lease_expires_at IS NULL)",
            name="consistent_execution_lease",
        ),
        CheckConstraint(
            "(state = 'SUCCEEDED' AND core_detail_id IS NOT NULL AND core_detail_id > 0 "
            "AND completed_at IS NOT NULL) "
            "OR (state <> 'SUCCEEDED' AND core_detail_id IS NULL)",
            name="consistent_core_success",
        ),
        CheckConstraint(
            "(state IN ('SUCCEEDED', 'REJECTED') AND completed_at IS NOT NULL) "
            "OR (state NOT IN ('SUCCEEDED', 'REJECTED') AND completed_at IS NULL)",
            name="consistent_completion_time",
        ),
        CheckConstraint(
            "core_command_id IS NULL OR core_command_id > 0", name="positive_core_command_id"
        ),
        CheckConstraint(
            "core_request_fingerprint IS NULL OR length(core_request_fingerprint) = 64",
            name="valid_core_request_fingerprint",
        ),
        CheckConstraint(
            "core_candidate_detail_id IS NULL OR "
            "(core_candidate_detail_id > 0 AND state = 'OUTCOME_UNKNOWN')",
            name="valid_candidate_detail_id",
        ),
        CheckConstraint(
            "core_candidate_command_id IS NULL OR "
            "(core_candidate_command_id > 0 AND core_candidate_detail_id IS NOT NULL)",
            name="valid_candidate_command_id",
        ),
        UniqueConstraint(
            "sender_user_id", "idempotency_key_hash", name="uq_transfer_sender_idempotency"
        ),
        UniqueConstraint("core_operation_key", name="uq_transfer_core_operation_key"),
        UniqueConstraint("core_detail_id", name="uq_transfer_core_detail_id"),
        UniqueConstraint("core_command_id", name="uq_transfer_core_command_id"),
        UniqueConstraint("core_candidate_detail_id", name="uq_transfer_core_candidate_detail_id"),
        Index("ix_transfer_workflows_sender_created", "sender_user_id", "created_at"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    sender_user_id: Mapped[UUID] = mapped_column(
        ForeignKey(User.id, ondelete="CASCADE", name="fk_transfer_sender_user"), nullable=False
    )
    # Snapshot for the canonical request; the live beneficiary remains the authorization source.
    recipient_user_id: Mapped[UUID] = mapped_column(nullable=False)
    beneficiary_id: Mapped[UUID | None] = mapped_column(
        ForeignKey(Beneficiary.id, ondelete="SET NULL", name="fk_transfer_beneficiary")
    )
    amount: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), default="NGN", server_default="NGN")
    idempotency_key_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    request_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    core_operation_key: Mapped[UUID] = mapped_column(default=uuid4, nullable=False)
    state: Mapped[str] = mapped_column(String(24), default="CREATED", server_default="CREATED")
    # Exact outbound identifiers/date/description, frozen before the first POST.
    # This snapshot lets retries reuse the identical Core payload and operation key.
    core_request_snapshot: Mapped[dict | None] = mapped_column(JSONB)
    core_request_fingerprint: Mapped[str | None] = mapped_column(String(64))
    core_detail_id: Mapped[int | None] = mapped_column(BigInteger)
    core_command_id: Mapped[int | None] = mapped_column(BigInteger)
    # Unverified Core receipt references are candidates only and never imply success.
    core_candidate_detail_id: Mapped[int | None] = mapped_column(BigInteger)
    core_candidate_command_id: Mapped[int | None] = mapped_column(BigInteger)
    first_submitted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_submitted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    lease_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_error_code: Mapped[str | None] = mapped_column(String(64))
    revision: Mapped[int] = mapped_column(default=1, server_default="1", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )
