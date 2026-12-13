from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, Response
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.core.errors import ApplicationError
from app.database.session import get_session
from app.modules.identity import devices, service, sessions
from app.modules.identity.emergency_lock import activate_emergency_lock
from app.modules.identity.rate_limit import enforce_auth_rate_limit
from app.modules.identity.schemas import (
    DeviceRequest,
    DeviceResponse,
    EmergencyLockRequest,
    LoginRequest,
    LoginResponse,
    RefreshRequest,
    RegistrationRequest,
    SessionResponse,
    UserResponse,
)
from app.modules.tiers.service import get_profile

router = APIRouter(tags=["Identity"])
bearer = HTTPBearer(auto_error=False)
DatabaseSession = Annotated[Session, Depends(get_session)]


def current_user(
    session: DatabaseSession,
    credential: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
) -> service.AuthenticatedUser:
    if credential is None:
        raise ApplicationError("unauthenticated", "Authentication required.", 401)
    return service.authenticate(session, credential.credentials)


CurrentUser = Annotated[service.AuthenticatedUser, Depends(current_user)]


def check_attempt(request: Request, action: str, contact: str) -> None:
    enforce_auth_rate_limit(
        request.app.state.redis,
        request.app.state.settings,
        action=action,
        peer=request.client.host if request.client else "unknown",
        contact=contact,
    )


@router.post("/auth/register", response_model=UserResponse, status_code=201)
def register(data: RegistrationRequest, request: Request, session: DatabaseSession) -> UserResponse:
    check_attempt(request, "register", data.contact)
    user = service.register_user(session, data, request.app.state.passwords)
    return UserResponse.model_validate(user)


@router.post("/auth/login", response_model=LoginResponse)
def login(data: LoginRequest, request: Request, session: DatabaseSession) -> LoginResponse:
    check_attempt(request, "login", data.contact)
    return service.login_user(
        session,
        data,
        request.app.state.passwords,
        request.app.state.settings.auth_access_minutes,
        request.app.state.settings.auth_refresh_days,
        request.app.state.settings.demo_tier_policy,
    )


@router.get("/me", response_model=UserResponse)
def profile(authenticated: CurrentUser, session: DatabaseSession, request: Request) -> UserResponse:
    return get_profile(session, authenticated, request.app.state.settings.demo_tier_policy)


@router.post("/auth/logout", status_code=204, response_class=Response)
def logout(authenticated: CurrentUser, session: DatabaseSession) -> Response:
    service.logout_user(session, authenticated)
    return Response(status_code=204)


@router.post("/me/emergency-lock", status_code=204, response_class=Response)
def emergency_lock(
    data: EmergencyLockRequest,
    request: Request,
    authenticated: CurrentUser,
    session: DatabaseSession,
) -> Response:
    check_attempt(request, "emergency_lock", authenticated.user.contact)
    activate_emergency_lock(
        session,
        authenticated,
        data.password.get_secret_value(),
        request.app.state.passwords,
    )
    return Response(status_code=204)


@router.post("/auth/refresh", response_model=LoginResponse)
def refresh(data: RefreshRequest, request: Request, session: DatabaseSession) -> LoginResponse:
    token = data.refresh_token.get_secret_value()
    check_attempt(request, "refresh", token)
    return sessions.refresh_session(
        session,
        token,
        request.app.state.settings.auth_access_minutes,
        request.app.state.settings.demo_tier_policy,
    )


@router.get("/auth/sessions", response_model=list[SessionResponse])
def session_list(
    authenticated: CurrentUser,
    session: DatabaseSession,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
) -> list[SessionResponse]:
    return [
        SessionResponse.model_validate(row)
        for row in sessions.list_sessions(session, authenticated.user.id, limit)
    ]


@router.delete("/auth/sessions/{session_id}", status_code=204, response_class=Response)
def session_revoke(
    session_id: UUID, authenticated: CurrentUser, session: DatabaseSession
) -> Response:
    sessions.revoke_session(session, authenticated.user.id, session_id)
    return Response(status_code=204)


@router.post("/devices", response_model=DeviceResponse, status_code=201)
def device_register(
    data: DeviceRequest, authenticated: CurrentUser, session: DatabaseSession
) -> DeviceResponse:
    return DeviceResponse.model_validate(
        devices.register_device(session, authenticated.user.id, data)
    )


@router.get("/devices", response_model=list[DeviceResponse])
def device_list(
    authenticated: CurrentUser,
    session: DatabaseSession,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
) -> list[DeviceResponse]:
    return [
        DeviceResponse.model_validate(row)
        for row in devices.list_devices(session, authenticated.user.id, limit)
    ]


@router.delete("/devices/{device_id}", status_code=204, response_class=Response)
def device_revoke(
    device_id: UUID, authenticated: CurrentUser, session: DatabaseSession
) -> Response:
    devices.revoke_device(session, authenticated.user.id, device_id)
    return Response(status_code=204)
