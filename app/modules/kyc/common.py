from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy.orm import Session

from app.core.errors import ApplicationError
from app.database.models import OutboxEvent
from app.modules.kyc.crypto import KycCipher
from app.modules.kyc.models import ACTIVE_STATUSES, KycAudit, KycSubmission
from app.modules.kyc.schemas import SubmissionResponse


def record_action(
    session: Session,
    row: KycSubmission,
    actor_id: UUID | None,
    action: str,
    before: str | None,
    reason: str | None = None,
) -> None:
    session.add(
        KycAudit(
            submission_id=row.id,
            actor_id=actor_id,
            action=action,
            submission_revision=row.revision,
            status_before=before,
            status_after=row.status,
            reason_code=reason,
        )
    )
    session.add(
        OutboxEvent(
            event_type=f"kyc.{action}",
            aggregate_type="user",
            aggregate_id=row.user_id,
            topic="credify.kyc.events",
            payload={
                "submission_id": str(row.id),
                "kind": row.kind,
                "status": row.status,
                "revision": row.revision,
            },
        )
    )


def check_revision(row: KycSubmission, expected: int) -> None:
    if row.revision != expected:
        raise ApplicationError(
            "kyc_revision_conflict", "Submission changed. Reload before retrying.", 409
        )


def require_data(row: KycSubmission, cipher: KycCipher | None) -> KycCipher:
    if row.encrypted_payload is None or row.expires_at <= datetime.now(UTC):
        raise ApplicationError("kyc_data_expired", "Submission data is no longer available.", 410)
    if cipher is None:
        raise ApplicationError(
            "kyc_unavailable", "KYC data access is temporarily unavailable.", 503
        )
    return cipher


def erase_data(row: KycSubmission, now: datetime) -> None:
    row.encrypted_payload = None
    row.identifier_last4 = None
    row.purged_at = now


def purge_expired_row(session: Session, row: KycSubmission, now: datetime) -> None:
    from app.modules.celebrations.service import clear_birthday_from_kyc

    before = row.status
    if row.status in ACTIVE_STATUSES:
        row.status = "EXPIRED"
    row.revision += 1
    erase_data(row, now)
    clear_birthday_from_kyc(session, row.user_id)
    record_action(session, row, None, "data_purged", before, "retention_expired")


def submission_response(row: KycSubmission) -> SubmissionResponse:
    retained = row.encrypted_payload is not None
    available = retained and row.expires_at > datetime.now(UTC)
    state = "AVAILABLE" if available else "EXPIRED" if retained else "PURGED"
    return SubmissionResponse(
        id=row.id,
        user_id=row.user_id,
        kind=row.kind,
        status=row.status,
        revision=row.revision,
        masked_identifier=f"*******{row.identifier_last4}" if available else None,
        data_available=available,
        data_state=state,
        consent_version=row.consent_version,
        consented_at=row.consented_at,
        created_at=row.created_at,
        expires_at=row.expires_at,
        purged_at=row.purged_at,
        reviewer_id=row.reviewer_id,
        reviewed_at=row.reviewed_at,
        reason_code=row.reason_code,
    )
