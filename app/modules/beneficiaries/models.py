from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base
from app.modules.identity.models import User


class Beneficiary(Base):
    """An owner's saved reference to another Credify user; no contact or core IDs."""

    __tablename__ = "beneficiaries"
    __table_args__ = (
        UniqueConstraint(
            "owner_user_id", "recipient_user_id", name="uq_beneficiaries_owner_recipient"
        ),
        CheckConstraint("owner_user_id <> recipient_user_id", name="not_self"),
        Index("ix_beneficiaries_recipient_user_id", "recipient_user_id"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    owner_user_id: Mapped[UUID] = mapped_column(
        ForeignKey(User.id, ondelete="CASCADE", name="fk_beneficiaries_owner_user"),
        nullable=False,
    )
    recipient_user_id: Mapped[UUID] = mapped_column(
        ForeignKey(User.id, ondelete="CASCADE", name="fk_beneficiaries_recipient_user"),
        nullable=False,
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
