import logging
from contextlib import asynccontextmanager
from time import perf_counter
from uuid import uuid4

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware

from app.api.router import router
from app.cache import build_redis
from app.core.config import Settings
from app.core.errors import error_response, register_error_handlers
from app.core.logging import configure_logging
from app.database.session import build_engine, build_session_factory
from app.modules.events.router import public_web_router
from app.modules.identity.passwords import PasswordSecurity
from app.modules.kyc.crypto import KycCipher

logger = logging.getLogger("credify")


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings if settings is not None else Settings()
    configure_logging(settings.log_level)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        engine = build_engine(settings)
        redis = build_redis(settings)
        app.state.engine = engine
        app.state.session_factory = build_session_factory(engine)
        app.state.redis = redis
        try:
            app.state.passwords = PasswordSecurity()
            app.state.kyc_cipher = (
                KycCipher(settings.kyc_encryption_keys) if settings.kyc_encryption_keys else None
            )
            yield
        finally:
            redis.close()
            engine.dispose()

    development_docs = settings.environment != "production"
    app = FastAPI(
        title="Credify API",
        version="0.1.0",
        description=(
            "Credify identity, self-declared demo KYC and core-banking foundation. "
            "Customer transfer workflows are pending."
        ),
        lifespan=lifespan,
        docs_url="/docs" if development_docs else None,
        redoc_url=None,
        openapi_url="/openapi.json" if development_docs else None,
    )
    app.state.settings = settings
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=False,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type", "Idempotency-Key"],
        expose_headers=["X-Request-ID"],
    )

    @app.middleware("http")
    async def request_context(request: Request, call_next):
        request.state.request_id = str(uuid4())
        started = perf_counter()
        try:
            response = await call_next(request)
        except Exception as exc:
            logger.error(
                "request_failed",
                extra={"request_id": request.state.request_id, "error_type": type(exc).__name__},
            )
            response = error_response(
                request, "internal_error", "An unexpected error occurred.", 500
            )
        response.headers["X-Request-ID"] = request.state.request_id
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Cache-Control"] = "no-store"
        route = request.scope.get("route")
        logger.info(
            "request_completed",
            extra={
                "request_id": request.state.request_id,
                "method": request.method,
                "route": getattr(route, "path", "<unmatched>"),
                "status": response.status_code,
                "duration_ms": round((perf_counter() - started) * 1000, 2),
            },
        )
        return response

    register_error_handlers(app)
    app.include_router(router)
    app.include_router(public_web_router)
    return app
