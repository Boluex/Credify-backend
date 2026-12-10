from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request
from redis.exceptions import RedisError

from app.core.errors import ApplicationError
from app.modules.identity.rate_limit import COUNT_WITH_EXPIRY
from app.modules.identity.router import CurrentUser, DatabaseSession
from app.modules.identity.service import AuthenticatedUser
from app.modules.kyc import review, service
from app.modules.kyc.schemas import (
    CONSENT_VERSION,
    ReviewRequest,
    RevisionRequest,
    SensitiveResponse,
    SubmissionRequest,
    SubmissionResponse,
)

router = APIRouter(tags=["Self-declared demo KYC"])


def require_admin(authenticated: CurrentUser) -> AuthenticatedUser:
    if authenticated.user.role != "admin":
        raise ApplicationError("forbidden", "Administrator access required.", 403)
    return authenticated


CurrentAdmin = Annotated[AuthenticatedUser, Depends(require_admin)]


@router.get("/kyc/policy")
def policy(request: Request) -> dict:
    settings = request.app.state.settings
    return {
        "enabled": settings.kyc_enabled,
        "consent_version": CONSENT_VERSION,
        "assessment_scope": "SELF_DECLARED_DEMO",
        "officially_verified": False,
        "synthetic_data_only": True,
        "retention_days": settings.kyc_retention_days,
        "notice": (
            "Synthetic self-declared data for a demo review. "
            "No official identity check is performed."
        ),
    }


@router.post("/kyc/submissions", response_model=SubmissionResponse, status_code=201)
def submit(
    data: SubmissionRequest, authenticated: CurrentUser, request: Request, session: DatabaseSession
) -> SubmissionResponse:
    settings = request.app.state.settings
    if not settings.kyc_enabled or request.app.state.kyc_cipher is None:
        raise ApplicationError("kyc_unavailable", "Demo KYC collection is not enabled.", 503)
    try:
        count = request.app.state.redis.eval(
            COUNT_WITH_EXPIRY,
            1,
            f"credify:kyc:submission:{authenticated.user.id}",
            3600,
        )
    except RedisError:
        raise ApplicationError(
            "kyc_unavailable", "Demo KYC collection is temporarily unavailable.", 503
        ) from None
    if count > settings.kyc_submission_attempts_per_hour:
        raise ApplicationError("rate_limited", "Please wait before submitting again.", 429)
    return service.submit_identity(
        session, authenticated, data, settings, request.app.state.kyc_cipher
    )


@router.get("/kyc/submissions", response_model=list[SubmissionResponse])
def owner_list(
    authenticated: CurrentUser,
    session: DatabaseSession,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
) -> list[SubmissionResponse]:
    return service.list_submissions(session, authenticated, limit)


@router.get("/kyc/submissions/{submission_id}", response_model=SubmissionResponse)
def owner_detail(
    submission_id: UUID, authenticated: CurrentUser, session: DatabaseSession
) -> SubmissionResponse:
    return service.get_submission(session, authenticated, submission_id)


@router.post("/kyc/submissions/{submission_id}/withdraw", response_model=SubmissionResponse)
def withdraw(
    submission_id: UUID, data: RevisionRequest, authenticated: CurrentUser, session: DatabaseSession
) -> SubmissionResponse:
    return service.withdraw_submission(
        session, authenticated, submission_id, data.expected_revision
    )


@router.get("/admin/kyc/submissions", response_model=list[SubmissionResponse])
def queue(
    authenticated: CurrentAdmin,
    session: DatabaseSession,
    status: Literal[
        "SUBMITTED", "UNDER_REVIEW", "APPROVED_BY_ADMIN_FOR_DEMO", "REJECTED"
    ] = "SUBMITTED",
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
) -> list[SubmissionResponse]:
    return review.list_review_queue(session, authenticated, status, limit)


@router.post(
    "/admin/kyc/submissions/{submission_id}/start-review", response_model=SubmissionResponse
)
def claim(
    submission_id: UUID,
    data: RevisionRequest,
    authenticated: CurrentAdmin,
    request: Request,
    session: DatabaseSession,
) -> SubmissionResponse:
    return review.start_review(
        session,
        authenticated,
        submission_id,
        data.expected_revision,
        request.app.state.settings,
        request.app.state.kyc_cipher,
    )


@router.post("/admin/kyc/submissions/{submission_id}/sensitive", response_model=SensitiveResponse)
def sensitive(
    submission_id: UUID,
    data: RevisionRequest,
    authenticated: CurrentAdmin,
    request: Request,
    session: DatabaseSession,
) -> SensitiveResponse:
    return review.read_sensitive_data(
        session,
        authenticated,
        submission_id,
        data.expected_revision,
        request.app.state.settings,
        request.app.state.kyc_cipher,
    )


@router.post("/admin/kyc/submissions/{submission_id}/review", response_model=SubmissionResponse)
def decide(
    submission_id: UUID,
    data: ReviewRequest,
    authenticated: CurrentAdmin,
    request: Request,
    session: DatabaseSession,
) -> SubmissionResponse:
    return review.decide_review(
        session,
        authenticated,
        submission_id,
        data,
        request.app.state.settings,
        request.app.state.kyc_cipher,
    )
