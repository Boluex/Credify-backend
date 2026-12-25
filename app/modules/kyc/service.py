from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.errors import ApplicationError
from app.modules.celebrations.service import clear_birthday_from_kyc, set_birthday_from_kyc
from app.modules.identity.authorization import lock_authorized_actor
from app.modules.identity.service import AuthenticatedUser
from app.modules.kyc.common import (
    check_revision,
    erase_data,
    purge_expired_row,
    record_action,
    submission_response,
)
from app.modules.kyc.crypto import KycCipher
from app.modules.kyc.models import ACTIVE_STATUSES, KycSubmission
from app.modules.kyc.schemas import SubmissionRequest, SubmissionResponse
from app.modules.tiers.eligibility import current_rule


def submit_identity(
    session: Session,
    authenticated: AuthenticatedUser,
    data: SubmissionRequest,
    settings: Settings,
    cipher: KycCipher | None,
) -> SubmissionResponse:
    if not settings.kyc_enabled or cipher is None:
        raise ApplicationError("kyc_unavailable", "Demo KYC collection is not enabled.", 503)
    try:
        with session.begin():
            actor = lock_authorized_actor(session, authenticated)
            now = datetime.now(UTC)
            active = list(
                session.scalars(
                    select(KycSubmission)
                    .where(
                        KycSubmission.user_id == actor.id,
                        KycSubmission.kind == data.kind,
                        KycSubmission.status.in_(ACTIVE_STATUSES),
                    )
                    .with_for_update()
                )
            )
            for previous in active:
                if previous.expires_at <= now:
                    purge_expired_row(session, previous, now)
                else:
                    raise ApplicationError(
                        "kyc_already_submitted",
                        "This identity kind already has an active submission.",
                        409,
                    )
            session.flush()
            identifier = uuid4()
            row = KycSubmission(
                id=identifier,
                user_id=actor.id,
                kind=data.kind,
                status="SUBMITTED",
                revision=1,
                encrypted_payload=cipher.encrypt(identifier, actor.id, data),
                identifier_last4=data.identifier.get_secret_value()[-4:],
                consent_version=data.consent_version,
                consented_at=now,
                expires_at=now + timedelta(days=settings.kyc_retention_days),
            )
            session.add(row)
            session.flush()
            set_birthday_from_kyc(session, actor.id, data.date_of_birth)
            record_action(session, row, actor.id, "submitted", None)
            if settings.demo_sandbox_enabled and settings.environment == "development":
                before = row.status
                row.status = "APPROVED_BY_ADMIN_FOR_DEMO"
                row.revision += 1
                row.reviewed_at = now
                row.reason_code = "demo_review_completed"
                record_action(
                    session,
                    row,
                    actor.id,
                    "approved_for_demo",
                    before,
                    "demo_review_completed",
                )
                session.flush()
                current_rule(session, actor, settings.demo_tier_policy)
            result = submission_response(row)
    except IntegrityError as exc:
        name = getattr(getattr(exc.orig, "diag", None), "constraint_name", None)
        if name == "uq_kyc_submissions_active_kind":
            raise ApplicationError(
                "kyc_already_submitted", "This identity kind already has an active submission.", 409
            ) from None
        raise
    return result


def list_submissions(
    session: Session, authenticated: AuthenticatedUser, limit: int
) -> list[SubmissionResponse]:
    with session.begin():
        actor = lock_authorized_actor(session, authenticated)
        rows = session.scalars(
            select(KycSubmission)
            .where(KycSubmission.user_id == actor.id)
            .order_by(KycSubmission.created_at.desc(), KycSubmission.id)
            .limit(limit)
        )
        return [submission_response(row) for row in rows]


def get_submission(
    session: Session, authenticated: AuthenticatedUser, submission_id: UUID
) -> SubmissionResponse:
    with session.begin():
        actor = lock_authorized_actor(session, authenticated)
        row = session.scalar(
            select(KycSubmission).where(
                KycSubmission.id == submission_id,
                KycSubmission.user_id == actor.id,
            )
        )
        if row is None:
            raise ApplicationError("not_found", "Submission not found.", 404)
        return submission_response(row)


def withdraw_submission(
    session: Session,
    authenticated: AuthenticatedUser,
    submission_id: UUID,
    expected: int,
) -> SubmissionResponse:
    with session.begin():
        actor = lock_authorized_actor(session, authenticated)
        row = session.scalar(
            select(KycSubmission)
            .where(
                KycSubmission.id == submission_id,
                KycSubmission.user_id == actor.id,
            )
            .with_for_update()
        )
        if row is None:
            raise ApplicationError("not_found", "Submission not found.", 404)
        check_revision(row, expected)
        if row.purged_at is None:
            before = row.status
            row.status = "WITHDRAWN"
            row.revision += 1
            erase_data(row, datetime.now(UTC))
            clear_birthday_from_kyc(session, actor.id)
            record_action(session, row, actor.id, "withdrawn", before, "customer_withdrawal")
        return submission_response(row)
