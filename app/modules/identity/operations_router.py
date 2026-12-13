from datetime import datetime
from uuid import UUID

from fastapi import APIRouter, Query, Request
from pydantic import BaseModel, ConfigDict
from sqlalchemy.engine import make_url

from app.core.errors import ApplicationError
from app.modules.identity.operations import list_operations_cases
from app.modules.identity.router import CurrentUser, DatabaseSession

router = APIRouter(prefix="/operations", tags=["Local operations"])


class OperationsCaseResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    workflow_id: UUID
    state: str
    created_at: datetime
    last_submitted_at: datetime | None
    lease_expired: bool
    candidate_receipt_available: bool
    last_error_code: str | None
    reservation_state: str


@router.get("/transfers/cases", response_model=list[OperationsCaseResponse])
def unresolved_cases(
    request: Request,
    authenticated: CurrentUser,
    session: DatabaseSession,
    limit: int = Query(default=50, ge=1, le=100),
) -> list[OperationsCaseResponse]:
    settings = request.app.state.settings
    url = make_url(settings.database_url.get_secret_value())
    if (
        settings.environment not in {"development", "test"}
        or url.host not in {"localhost", "127.0.0.1"}
        or url.database not in {"credify_app", "credify_test"}
    ):
        raise ApplicationError("not_found", "Route not available.", 404)
    return [
        OperationsCaseResponse.model_validate(row)
        for row in list_operations_cases(session, authenticated, limit=limit)
    ]
