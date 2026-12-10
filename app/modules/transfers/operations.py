"""Read-only diagnostics for unresolved local synthetic transfer outcomes."""

from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import Session

from app.modules.tiers.models import LimitReservation
from app.modules.transfers.models import TransferWorkflow


@dataclass(frozen=True)
class UnknownTransferCase:
    workflow_id: UUID
    state: str
    created_at: datetime
    last_submitted_at: datetime | None
    lease_expired: bool
    candidate_receipt_available: bool
    last_error_code: str | None
    reservation_state: str


def list_unknown_transfer_cases(session: Session, *, limit: int = 50) -> list[UnknownTransferCase]:
    """List unresolved cases without exposing customer data or mutating workflow state."""
    if not 1 <= limit <= 100:
        raise ValueError("limit must be between 1 and 100")

    now = datetime.now(UTC)
    rows = session.execute(
        select(
            TransferWorkflow.id,
            TransferWorkflow.state,
            TransferWorkflow.created_at,
            TransferWorkflow.last_submitted_at,
            TransferWorkflow.lease_expires_at,
            TransferWorkflow.core_candidate_detail_id,
            TransferWorkflow.last_error_code,
            LimitReservation.state,
        )
        .outerjoin(LimitReservation, LimitReservation.workflow_id == TransferWorkflow.id)
        .where(
            or_(
                TransferWorkflow.state == "OUTCOME_UNKNOWN",
                and_(
                    TransferWorkflow.state == "SUBMITTING",
                    TransferWorkflow.lease_expires_at <= now,
                ),
            )
        )
        .order_by(
            func.coalesce(TransferWorkflow.last_submitted_at, TransferWorkflow.created_at),
            TransferWorkflow.id,
        )
        .limit(limit)
    ).all()
    return [
        UnknownTransferCase(
            workflow_id=workflow_id,
            state=state,
            created_at=created_at,
            last_submitted_at=last_submitted_at,
            lease_expired=(
                state == "SUBMITTING" and lease_expires_at is not None and lease_expires_at <= now
            ),
            candidate_receipt_available=candidate_detail_id is not None,
            last_error_code=error_code,
            reservation_state=reservation_state or "MISSING",
        )
        for (
            workflow_id,
            state,
            created_at,
            last_submitted_at,
            lease_expires_at,
            candidate_detail_id,
            error_code,
            reservation_state,
        ) in rows
    ]
