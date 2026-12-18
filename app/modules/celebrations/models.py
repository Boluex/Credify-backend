from datetime import datetime
from uuid import UUID

from sqlalchemy import JSON, Boolean, CheckConstraint, DateTime, ForeignKey, Integer, String, func
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base


class CelebrationPreferences(Base):
    __tablename__ = "celebration_preferences"
    __table_args__ = (
        CheckConstraint("birthday_month BETWEEN 1 AND 12", name="birthday_month_range"),
        CheckConstraint("birthday_day BETWEEN 1 AND 31", name="birthday_day_range"),
        CheckConstraint(
            "(birthday_month IS NULL) = (birthday_day IS NULL)",
            name="birthday_parts_together",
        ),
        CheckConstraint(
            "birthday_source IN ('manual', 'kyc') OR birthday_source IS NULL",
            name="birthday_source_valid",
        ),
        CheckConstraint(
            "(birthday_source IS NULL) = (birthday_month IS NULL)",
            name="birthday_source_with_date",
        ),
    )

    owner_id: Mapped[UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    events: Mapped[dict[str, bool]] = mapped_column(JSON, nullable=False)
    onboarding_completed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    birthday_month: Mapped[int | None] = mapped_column(Integer)
    birthday_day: Mapped[int | None] = mapped_column(Integer)
    birthday_source: Mapped[str | None] = mapped_column(String(10))
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )
