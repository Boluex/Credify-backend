from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.errors import ApplicationError
from app.modules.identity.authorization import lock_authorized_actor
from app.modules.identity.service import AuthenticatedUser
from app.modules.kyc.common import check_revision, record_action, require_data, submission_response
from app.modules.kyc.crypto import KycCipher
from app.modules.kyc.models import KycAudit, KycSubmission
from app.modules.kyc.schemas import ReviewRequest, SensitiveResponse, SubmissionResponse


def lock_review(
    session: Session,
    authenticated: AuthenticatedUser,
    submission_id: UUID,
    settings: Settings,
) -> KycSubmission:
    owner_id = session.scalar(
        select(KycSubmission.user_id).where(KycSubmission.id == submission_id)
    )
    if owner_id is None:
        raise ApplicationError("not_found", "Submission not found.", 404)
    actor = lock_authorized_actor(
        session,
        authenticated,
        subject_id=owner_id,
        require_admin=True,
        recent_minutes=settings.kyc_admin_recent_minutes,
    )
    if actor.id == owner_id:
        raise ApplicationError(
            "self_review_forbidden", "An administrator cannot review their own submission.", 403
        )
    row = session.scalar(
        select(KycSubmission)
        .where(KycSubmission.id == submission_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if row is None:
        raise ApplicationError("not_found", "Submission not found.", 404)
    return row


def list_review_queue(
    session: Session,
    authenticated: AuthenticatedUser,
    status: str,
    limit: int,
) -> list[SubmissionResponse]:
    with session.begin():
        actor = lock_authorized_actor(session, authenticated, require_admin=True)
        rows = session.scalars(
            select(KycSubmission)
            .where(
                KycSubmission.status == status,
                KycSubmission.expires_at > datetime.now(UTC),
                KycSubmission.encrypted_payload.is_not(None),
                KycSubmission.user_id != actor.id,
            )
            .order_by(KycSubmission.created_at, KycSubmission.id)
            .limit(limit)
        )
        return [submission_response(row) for row in rows]


def start_review(
    session: Session,
    authenticated: AuthenticatedUser,
    submission_id: UUID,
    expected: int,
    settings: Settings,
    cipher: KycCipher | None,
) -> SubmissionResponse:
    with session.begin():
        row = lock_review(session, authenticated, submission_id, settings)
        check_revision(row, expected)
        require_data(row, cipher)
        if row.status == "UNDER_REVIEW" and row.reviewer_id == authenticated.user.id:
            return submission_response(row)
        if row.status != "SUBMITTED" and not (
            row.status == "UNDER_REVIEW" and row.reviewer_id is None
        ):
            raise ApplicationError(
                "kyc_review_conflict", "Submission is not available for this review.", 409
            )
        before = row.status
        row.status = "UNDER_REVIEW"
        row.reviewer_id = authenticated.user.id
        row.revision += 1
        record_action(session, row, authenticated.user.id, "review_started", before)
        return submission_response(row)


def require_reviewer(row: KycSubmission, authenticated: AuthenticatedUser) -> None:
    if row.status != "UNDER_REVIEW" or row.reviewer_id != authenticated.user.id:
        raise ApplicationError(
            "kyc_review_conflict", "Claim this submission before reviewing it.", 409
        )


def read_sensitive_data(
    session: Session,
    authenticated: AuthenticatedUser,
    submission_id: UUID,
    expected: int,
    settings: Settings,
    cipher: KycCipher | None,
) -> SensitiveResponse:
    with session.begin():
        row = lock_review(session, authenticated, submission_id, settings)
        check_revision(row, expected)
        require_reviewer(row, authenticated)
        encryption = require_data(row, cipher)
        data = encryption.decrypt(row.id, row.user_id, row.kind, row.encrypted_payload)
        record_action(session, row, authenticated.user.id, "sensitive_accessed", row.status)
        result = SensitiveResponse(
            submission_id=row.id,
            kind=row.kind,
            identifier=data.identifier.get_secret_value(),
            legal_name=data.legal_name.get_secret_value(),
            date_of_birth=data.date_of_birth,
        )
    return result


def decide_review(
    session: Session,
    authenticated: AuthenticatedUser,
    submission_id: UUID,
    data: ReviewRequest,
    settings: Settings,
    cipher: KycCipher | None,
) -> SubmissionResponse:
    with session.begin():
        row = lock_review(session, authenticated, submission_id, settings)
        check_revision(row, data.expected_revision)
        require_reviewer(row, authenticated)
        require_data(row, cipher)
        if data.decision == "APPROVED_BY_ADMIN_FOR_DEMO":
            encryption = require_data(row, cipher)
            encryption.decrypt(row.id, row.user_id, row.kind, row.encrypted_payload)
            accessed = session.scalar(
                select(KycAudit.id)
                .where(
                    KycAudit.submission_id == row.id,
                    KycAudit.actor_id == authenticated.user.id,
                    KycAudit.action == "sensitive_accessed",
                    KycAudit.submission_revision == row.revision,
                )
                .limit(1)
            )
            if accessed is None:
                raise ApplicationError(
                    "kyc_review_required", "Review the protected data before demo approval.", 409
                )
        before = row.status
        row.status = data.decision
        row.revision += 1
        row.reason_code = data.reason_code
        row.reviewed_at = datetime.now(UTC)
        record_action(
            session, row, authenticated.user.id, "review_decided", before, data.reason_code
        )
        return submission_response(row)
