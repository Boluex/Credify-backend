from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import ApplicationError
from app.modules.kyc.common import purge_expired_row, record_action
from app.modules.kyc.crypto import KycCipher
from app.modules.kyc.models import KycSubmission


def purge_expired(session: Session, batch_size: int) -> int:
    now = datetime.now(UTC)
    with session.begin():
        rows = list(
            session.scalars(
                select(KycSubmission)
                .where(
                    KycSubmission.purged_at.is_(None),
                    KycSubmission.expires_at <= now,
                )
                .order_by(KycSubmission.expires_at, KycSubmission.id)
                .limit(batch_size)
                .with_for_update(skip_locked=True)
            )
        )
        for row in rows:
            purge_expired_row(session, row, now)
    return len(rows)


def rotate_keys(
    session: Session, cipher: KycCipher | None, batch_size: int, after_id: UUID | None = None
) -> tuple[int, int, UUID | None]:
    if cipher is None:
        raise ApplicationError("kyc_unavailable", "Configure encryption keys before rotation.", 503)
    rotated = 0
    with session.begin():
        query = select(KycSubmission).where(
            KycSubmission.encrypted_payload.is_not(None),
            KycSubmission.expires_at > datetime.now(UTC),
        )
        if after_id is not None:
            query = query.where(KycSubmission.id > after_id)
        rows = list(
            session.scalars(query.order_by(KycSubmission.id).limit(batch_size).with_for_update())
        )
        for row in rows:
            replacement = cipher.rotate(row.id, row.user_id, row.kind, row.encrypted_payload)
            if replacement is not None:
                row.encrypted_payload = replacement
                record_action(session, row, None, "key_rotated", row.status)
                rotated += 1
    return len(rows), rotated, rows[-1].id if rows else after_id
