from datetime import UTC, datetime, timedelta
from functools import lru_cache
from uuid import UUID

from fastapi import APIRouter, Request
from redis.exceptions import RedisError
from sqlalchemy import select

from app.core.errors import ApplicationError
from app.modules.identity.authorization import lock_authorized_actor
from app.modules.identity.rate_limit import COUNT_WITH_EXPIRY
from app.modules.identity.router import CurrentUser, DatabaseSession
from app.modules.liveness.models import LivenessAttempt
from app.modules.liveness.provider import (
    MAX_BYTES,
    Assessment,
    OnnxLivenessProvider,
    decode_capture,
)

router = APIRouter(prefix="/liveness/attempts", tags=["Passive liveness demo"])


@lru_cache(maxsize=1)
def _provider() -> OnnxLivenessProvider:
    return OnnxLivenessProvider()


def _response(attempt: LivenessAttempt) -> dict:
    status = attempt.status
    if status in {"PENDING", "PROCESSING"} and attempt.expires_at <= datetime.now(UTC):
        status = "EXPIRED"
    return {
        "id": str(attempt.id),
        "status": status,
        "reason": attempt.reason,
        "expires_at": attempt.expires_at.isoformat(),
        "identity_verified": False,
        "account_holder_authenticated": False,
    }


@router.post("", status_code=201)
def create_attempt(request: Request, authenticated: CurrentUser, session: DatabaseSession) -> dict:
    try:
        count = request.app.state.redis.eval(
            COUNT_WITH_EXPIRY, 1, f"credify:liveness:attempt:{authenticated.user.id}", 3600
        )
    except RedisError:
        raise ApplicationError(
            "liveness_unavailable", "Liveness assessment is unavailable.", 503
        ) from None
    if count > 10:
        raise ApplicationError("rate_limited", "Please wait before trying again.", 429)
    with session.begin():
        actor = lock_authorized_actor(session, authenticated)
        attempt = LivenessAttempt(
            owner_id=actor.id, expires_at=datetime.now(UTC) + timedelta(minutes=5)
        )
        session.add(attempt)
        session.flush()
    return _response(attempt)


@router.get("/{attempt_id}")
def get_attempt(attempt_id: UUID, authenticated: CurrentUser, session: DatabaseSession) -> dict:
    with session.begin():
        attempt = session.scalar(
            select(LivenessAttempt).where(
                LivenessAttempt.id == attempt_id, LivenessAttempt.owner_id == authenticated.user.id
            )
        )
        if attempt is None:
            raise ApplicationError("not_found", "Liveness attempt not found.", 404)
        return _response(attempt)


@router.post("/{attempt_id}/capture")
async def capture(
    attempt_id: UUID,
    request: Request,
    authenticated: CurrentUser,
    session: DatabaseSession,
) -> dict:
    if request.headers.get("content-type", "").split(";", 1)[0].lower() != "image/jpeg":
        raise ApplicationError("invalid_capture", "A JPEG capture is required.", 415)
    try:
        declared_length = int(request.headers.get("content-length", "0") or "0")
    except ValueError:
        declared_length = 0
    if declared_length > MAX_BYTES:
        raise ApplicationError("capture_too_large", "The capture is too large.", 413)
    parts = bytearray()
    async for chunk in request.stream():
        if len(parts) + len(chunk) > MAX_BYTES:
            raise ApplicationError("capture_too_large", "The capture is too large.", 413)
        parts.extend(chunk)
    if not parts:
        raise ApplicationError("invalid_capture", "A JPEG capture is required.", 400)

    decoded = decode_capture(bytes(parts))
    if isinstance(decoded, Assessment):
        parts.clear()
        raise ApplicationError("invalid_capture", "A valid JPEG capture is required.", 400)
    del decoded

    with session.begin():
        actor = lock_authorized_actor(session, authenticated)
        attempt = session.scalar(
            select(LivenessAttempt)
            .where(LivenessAttempt.id == attempt_id, LivenessAttempt.owner_id == actor.id)
            .with_for_update()
        )
        if attempt is None:
            raise ApplicationError("not_found", "Liveness attempt not found.", 404)
        if attempt.expires_at <= datetime.now(UTC):
            raise ApplicationError("challenge_expired", "Start a new liveness check.", 409)
        if attempt.status != "PENDING":
            raise ApplicationError("challenge_consumed", "Start a new liveness check.", 409)
        attempt.status = "PROCESSING"

    try:
        import asyncio

        provider = getattr(request.app.state, "liveness_provider", None) or _provider()
        assessment = await asyncio.wait_for(
            asyncio.to_thread(provider.assess, bytes(parts)), timeout=8
        )
    except Exception:
        assessment = Assessment("INCONCLUSIVE", "assessment_unavailable")
    finally:
        parts.clear()
    with session.begin():
        attempt = session.scalar(
            select(LivenessAttempt)
            .where(
                LivenessAttempt.id == attempt_id, LivenessAttempt.owner_id == authenticated.user.id
            )
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if attempt is None or attempt.status != "PROCESSING":
            raise ApplicationError("challenge_consumed", "Start a new liveness check.", 409)
        completed_at = datetime.now(UTC)
        if attempt.expires_at <= completed_at:
            attempt.status = "INCONCLUSIVE"
            attempt.reason = "challenge_expired"
        else:
            attempt.status = assessment.status
            attempt.reason = assessment.reason
        attempt.completed_at = completed_at
    return _response(attempt)
