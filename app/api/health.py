from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from redis.exceptions import RedisError
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from app.database.revision import SCHEMA_REVISION

router = APIRouter(prefix="/health", tags=["Health"])


@router.get("/live")
def liveness() -> dict[str, str]:
    return {"status": "alive"}


@router.get("/ready", responses={503: {"description": "Foundation dependencies unavailable"}})
def readiness(request: Request) -> JSONResponse:
    checks = {"database": "unavailable", "redis": "unavailable"}
    try:
        with request.app.state.engine.connect() as connection:
            revisions = set(connection.scalars(text("SELECT version_num FROM alembic_version")))
            checks["database"] = "ok" if revisions == {SCHEMA_REVISION} else "migration_required"
    except SQLAlchemyError:
        # Do not return connection strings or exception text in public probes.
        checks["database"] = "unavailable"
    try:
        if request.app.state.redis.ping():
            checks["redis"] = "ok"
    except RedisError:
        checks["redis"] = "unavailable"
    ready = all(value == "ok" for value in checks.values())
    return JSONResponse(
        status_code=200 if ready else 503,
        content={"status": "ready" if ready else "not_ready", "checks": checks},
    )
