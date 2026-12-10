from collections.abc import Iterator

from fastapi import Request
from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import Settings


def build_engine(settings: Settings) -> Engine:
    return create_engine(
        settings.database_url.get_secret_value(),
        pool_pre_ping=True,
        pool_size=5,
        max_overflow=5,
        pool_timeout=settings.dependency_timeout_seconds,
        hide_parameters=True,
        connect_args={
            "connect_timeout": settings.dependency_timeout_seconds,
            "options": f"-c statement_timeout={settings.dependency_timeout_seconds * 1000}",
        },
    )


def build_session_factory(engine: Engine) -> sessionmaker[Session]:
    return sessionmaker(bind=engine, expire_on_commit=False)


def get_session(request: Request) -> Iterator[Session]:
    """Callers own explicit `with session.begin()` commit/rollback boundaries."""
    with request.app.state.session_factory() as session:
        yield session
