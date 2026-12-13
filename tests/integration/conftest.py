import io
import logging
import os
from pathlib import Path
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

from app.core.config import Settings
from app.core.logging import JsonFormatter
from app.main import create_app


@pytest.fixture(scope="session")
def database():
    url = os.environ.get("CREDIFY_TEST_DATABASE_URL")
    if not url:
        pytest.skip("Run uv run python scripts/test_integration.py for isolated service tests")
    parsed = make_url(url)
    if parsed.database != "credify_test" or parsed.drivername != "postgresql+psycopg":
        pytest.fail("Integration tests require an explicit PostgreSQL credify_test database")
    config = Config(str(Path(__file__).resolve().parents[2] / "alembic.ini"))
    config.attributes["database_url"] = url
    command.upgrade(config, "head")
    engine = create_engine(url, hide_parameters=True)
    yield engine, config
    engine.dispose()


@pytest.fixture(autouse=True)
def clean_test_tables(database):
    engine, _ = database
    with engine.begin() as connection:
        connection.execute(text("DELETE FROM operations_access_audit"))
        connection.execute(text("DELETE FROM operations_grant_audit"))
        connection.execute(text("DELETE FROM operations_grants"))
        connection.execute(text("DELETE FROM consumer_inbox"))
        connection.execute(text("DELETE FROM outbox_events"))
        connection.execute(text("DELETE FROM security_audit"))
        connection.execute(text("DELETE FROM users"))


@pytest.fixture
def identity_api(database):
    redis_url = os.environ.get("CREDIFY_TEST_REDIS_URL")
    if not redis_url:
        pytest.skip("Run the integration helper with the dedicated Redis server")
    engine, _ = database
    settings = Settings(
        _env_file=None,
        environment="test",
        database_url=engine.url.render_as_string(hide_password=False),
        redis_url=redis_url,
        auth_ip_attempts=1000,
        auth_contact_attempts=100,
    )
    payload = {
        "full_name": "Synthetic Learner",
        "contact": f"learner-{uuid4().hex}@example.com",
        "password": "a strong synthetic passphrase",
    }
    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    handler.setFormatter(JsonFormatter())
    with TestClient(create_app(settings), client=(f"test-{uuid4().hex}", 5000)) as api:
        logging.getLogger("credify").handlers = [handler]
        yield api, payload, engine, stream
