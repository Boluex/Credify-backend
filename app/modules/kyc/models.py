from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, LargeBinary, String, func, text
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base
from app.modules.identity.models import User

ACTIVE_STATUSES = ("SUBMITTED", "UNDER_REVIEW", "APPROVED_BY_ADMIN_FOR_DEMO")
STATUSES = (*ACTIVE_STATUSES, "REJECTED", "WITHDRAWN", "EXPIRED")


class KycSubmission(Base):
    __tablename__ = "kyc_submissions"
    __table_args__ = (
        CheckConstraint("kind IN ('bvn', 'nin')", name="valid_kind"),
        CheckConstraint(
            "status IN (" + ", ".join(repr(s) for s in STATUSES) + ")", name="valid_status"
        ),
        CheckConstraint("revision >= 1", name="positive_revision"),
        CheckConstraint(
            "(encrypted_payload IS NULL AND identifier_last4 IS NULL AND purged_at IS NOT NULL) OR "
            "(encrypted_payload IS NOT NULL AND identifier_last4 IS NOT NULL "
            "AND purged_at IS NULL)",
            name="consistent_protected_data",
        ),
        CheckConstraint(
            "status NOT IN ('SUBMITTED', 'UNDER_REVIEW', 'APPROVED_BY_ADMIN_FOR_DEMO') "
            "OR encrypted_payload IS NOT NULL",
            name="active_requires_data",
        ),
        CheckConstraint(
            "status NOT IN ('WITHDRAWN', 'EXPIRED') OR encrypted_payload IS NULL",
            name="erased_status_requires_purge",
        ),
        Index(
            "uq_kyc_submissions_active_kind",
            "user_id",
            "kind",
            unique=True,
            postgresql_where=text(
                "status IN ('SUBMITTED', 'UNDER_REVIEW', 'APPROVED_BY_ADMIN_FOR_DEMO')"
            ),
        ),
        Index(
            "ix_kyc_submissions_retention", "expires_at", postgresql_where=text("purged_at IS NULL")
        ),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    user_id: Mapped[UUID] = mapped_column(ForeignKey(User.id, ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(3))
    status: Mapped[str] = mapped_column(String(40), default="SUBMITTED", server_default="SUBMITTED")
    revision: Mapped[int] = mapped_column(default=1, server_default="1")
    encrypted_payload: Mapped[bytes | None] = mapped_column(LargeBinary)
    identifier_last4: Mapped[str | None] = mapped_column(String(4))
    consent_version: Mapped[str] = mapped_column(String(50))
    consented_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    purged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    reviewer_id: Mapped[UUID | None] = mapped_column(ForeignKey(User.id, ondelete="SET NULL"))
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    reason_code: Mapped[str | None] = mapped_column(String(40))


class KycAudit(Base):
    __tablename__ = "kyc_audit"

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    submission_id: Mapped[UUID] = mapped_column(
        ForeignKey("kyc_submissions.id", ondelete="CASCADE"), index=True
    )
    actor_id: Mapped[UUID | None] = mapped_column(ForeignKey(User.id, ondelete="SET NULL"))
    action: Mapped[str] = mapped_column(String(40))
    submission_revision: Mapped[int]
    status_before: Mapped[str | None] = mapped_column(String(40))
    status_after: Mapped[str] = mapped_column(String(40))
    reason_code: Mapped[str | None] = mapped_column(String(40))
    occurred_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
