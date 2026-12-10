import os
from types import SimpleNamespace
from uuid import uuid4

import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from fastapi.testclient import TestClient
from redis import Redis
from sqlalchemy import inspect, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.database.base import Base
from app.database.models import ConsumerInbox, OutboxEvent
from app.database.session import build_session_factory, get_session
from app.main import create_app

pytestmark = pytest.mark.integration


def event(**overrides):
    values = {
        "event_type": "account.created",
        "aggregate_type": "account",
        "aggregate_id": uuid4(),
        "topic": "credify.account.events",
        "payload": {"status": "created"},
    }
    return OutboxEvent(**{**values, **overrides})


def test_migration_upgrade_downgrade_and_metadata_match(database):
    engine, config = database
    with engine.connect() as connection:
        assert compare_metadata(MigrationContext.configure(connection), Base.metadata) == []
    command.downgrade(config, "base")
    assert "outbox_events" not in inspect(engine).get_table_names()
    assert "consumer_inbox" not in inspect(engine).get_table_names()
    command.upgrade(config, "head")
    assert "outbox_events" in inspect(engine).get_table_names()
    command.check(config)


def test_outbox_commit_persists_uuid_json_and_timezone(database):
    engine, _ = database
    record = event()
    with Session(engine) as session, session.begin():
        session.add(record)
        session.flush()
        event_id = record.event_id
    with Session(engine) as session:
        stored = session.get(OutboxEvent, event_id)
        assert stored.payload == {"status": "created"}
        assert stored.occurred_at.tzinfo is not None
        assert stored.published_at is None
        assert stored.attempts == 0


def test_request_session_rolls_back_a_failed_unit_of_work(database):
    engine, _ = database
    request = SimpleNamespace(
        app=SimpleNamespace(state=SimpleNamespace(session_factory=build_session_factory(engine)))
    )
    dependency = get_session(request)
    session = next(dependency)
    with pytest.raises(RuntimeError), session.begin():
        session.add(event())
        session.flush()
        raise RuntimeError("Simulated business operation failure")
    dependency.close()
    with Session(engine) as session:
        assert session.scalar(select(OutboxEvent)) is None


def test_closing_session_without_explicit_commit_does_not_persist(database):
    engine, _ = database
    with Session(engine) as session:
        session.add(event())
        session.flush()
    with Session(engine) as session:
        assert session.scalar(select(OutboxEvent)) is None


def test_inbox_deduplicates_per_consumer_group(database):
    engine, _ = database
    event_id = uuid4()
    with Session(engine) as session, session.begin():
        session.add(ConsumerInbox(consumer_group="audit", event_id=event_id))
    with pytest.raises(IntegrityError), Session(engine) as session, session.begin():
        session.add(ConsumerInbox(consumer_group="audit", event_id=event_id))
        session.flush()
    with Session(engine) as session, session.begin():
        session.add(ConsumerInbox(consumer_group="notification", event_id=event_id))


@pytest.mark.parametrize("overrides", [{"event_version": 0}, {"attempts": -1}])
def test_database_enforces_event_constraints(database, overrides):
    engine, _ = database
    with pytest.raises(IntegrityError), Session(engine) as session, session.begin():
        session.add(event(**overrides))
        session.flush()


def test_real_readiness_and_redis_expiry(database):
    engine, _ = database
    redis_url = os.environ.get("CREDIFY_TEST_REDIS_URL")
    if not redis_url:
        pytest.skip("Set CREDIFY_TEST_REDIS_URL for real Redis checks")
    settings = Settings(
        _env_file=None,
        environment="test",
        database_url=engine.url.render_as_string(hide_password=False),
        redis_url=redis_url,
    )
    with TestClient(create_app(settings)) as client:
        response = client.get("/api/v1/health/ready")
        assert response.status_code == 200
        assert response.json()["checks"] == {"database": "ok", "redis": "ok"}
    redis = Redis.from_url(redis_url)
    key = f"credify:test:{uuid4()}"
    try:
        redis.set(key, "temporary", ex=30)
        assert 0 < redis.ttl(key) <= 30
        assert redis.get(key) == b"temporary"
    finally:
        redis.delete(key)
        redis.close()
