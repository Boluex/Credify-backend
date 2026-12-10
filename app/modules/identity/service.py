import hashlib
import re
import secrets
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import and_, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.errors import ApplicationError
from app.core.tier_policy import DemoTierPolicy
from app.database.models import OutboxEvent
from app.modules.identity.models import AuthSession, Device, RefreshCredential, User
from app.modules.identity.passwords import PasswordSecurity
from app.modules.identity.schemas import (
    LoginRequest,
    LoginResponse,
    RegistrationRequest,
    UserResponse,
)
from app.modules.tiers.eligibility import current_rule


@dataclass(frozen=True)
class AuthenticatedUser:
    user: User
    session_id: UUID


def identity_event(session: Session, user_id: UUID, event_type: str, payload: dict) -> None:
    session.add(
        OutboxEvent(
            event_type=event_type,
            aggregate_type="user",
            aggregate_id=user_id,
            topic="credify.identity.events",
            payload=payload,
        )
    )


def register_user(session: Session, data: RegistrationRequest, passwords: PasswordSecurity) -> User:
    password_hash = passwords.hash(data.password.get_secret_value())
    user = User(
        full_name=data.full_name,
        contact=data.contact,
        contact_kind="phone" if data.contact.startswith("+") else "email",
        password_hash=password_hash,
    )
    try:
        with session.begin():
            session.add(user)
            session.flush()
            identity_event(
                session, user.id, "identity.registered", {"contact_kind": user.contact_kind}
            )
    except IntegrityError as exc:
        constraint = getattr(getattr(exc.orig, "diag", None), "constraint_name", None)
        if constraint == "uq_users_contact":
            raise ApplicationError(
                "registration_conflict", "Registration could not be completed.", 409
            ) from None
        raise
    return user


def login_user(
    session: Session,
    data: LoginRequest,
    passwords: PasswordSecurity,
    access_minutes: int,
    refresh_days: int,
    policy: DemoTierPolicy | None = None,
) -> LoginResponse:
    with session.begin():
        user = session.scalar(select(User).where(User.contact == data.contact).with_for_update())
        valid_password = passwords.verify(
            data.password.get_secret_value(), user.password_hash if user else None
        )
        if not valid_password or user is None or not user.is_active or user.is_locked:
            raise ApplicationError("invalid_credentials", "Invalid credentials.", 401)
        current_rule(session, user, policy or DemoTierPolicy())
        if passwords.needs_rehash(user.password_hash):
            user.password_hash = passwords.hash(data.password.get_secret_value())
        if data.device_id is not None:
            device = session.scalar(
                select(Device).where(
                    Device.id == data.device_id,
                    Device.user_id == user.id,
                    Device.revoked_at.is_(None),
                )
            )
            if device is None:
                raise ApplicationError("invalid_credentials", "Invalid credentials.", 401)
        raw_token = "ca_" + secrets.token_urlsafe(32)
        refresh_token = "cr_" + secrets.token_urlsafe(32)
        now = datetime.now(UTC)
        credential = AuthSession(
            user_id=user.id,
            device_id=data.device_id,
            token_hash=hashlib.sha256(raw_token.encode()).hexdigest(),
            expires_at=now + timedelta(minutes=access_minutes),
            refresh_expires_at=now + timedelta(days=refresh_days),
        )
        session.add(credential)
        session.flush()
        session.add(
            RefreshCredential(
                token_hash=hashlib.sha256(refresh_token.encode()).hexdigest(),
                session_id=credential.id,
            )
        )
        identity_event(
            session, user.id, "identity.session_started", {"session_id": str(credential.id)}
        )
    return LoginResponse(
        access_token=raw_token,
        refresh_token=refresh_token,
        session_id=credential.id,
        expires_in=access_minutes * 60,
        refresh_expires_in=refresh_days * 86400,
        user=UserResponse.model_validate(user),
    )


def authenticate(session: Session, token: str) -> AuthenticatedUser:
    error = ApplicationError("unauthenticated", "Authentication required.", 401)
    if not re.fullmatch(r"ca_[a-zA-Z0-9_-]{43}", token):
        raise error
    digest = hashlib.sha256(token.encode()).hexdigest()
    with session.begin():
        record = session.execute(
            select(User, AuthSession.id)
            .join(AuthSession, AuthSession.user_id == User.id)
            .outerjoin(Device, and_(Device.id == AuthSession.device_id, Device.user_id == User.id))
            .where(
                AuthSession.token_hash == digest,
                AuthSession.revoked_at.is_(None),
                AuthSession.expires_at > datetime.now(UTC),
                User.is_active.is_(True),
                User.is_locked.is_(False),
                or_(
                    AuthSession.device_id.is_(None),
                    and_(Device.id.is_not(None), Device.revoked_at.is_(None)),
                ),
            )
        ).first()
        if record is None:
            raise error
        return AuthenticatedUser(record[0], record[1])


def logout_user(session: Session, authenticated: AuthenticatedUser) -> None:
    with session.begin():
        session.scalar(select(User).where(User.id == authenticated.user.id).with_for_update())
        credential = session.scalar(
            select(AuthSession)
            .where(
                AuthSession.id == authenticated.session_id,
                AuthSession.user_id == authenticated.user.id,
            )
            .with_for_update()
        )
        if credential is not None and credential.revoked_at is None:
            credential.revoked_at = datetime.now(UTC)
            identity_event(
                session,
                authenticated.user.id,
                "identity.session_ended",
                {
                    "session_id": str(credential.id),
                },
            )
