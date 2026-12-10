import io
import logging
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.core.logging import JsonFormatter
from app.core.tier_policy import DemoTierPolicy
from app.database.revision import SCHEMA_REVISION
from app.main import create_app


@pytest.fixture
def demo_policy_data():
    # Test arithmetic only: these are not an approved product or regulatory policy.
    return {
        "enabled": True,
        "version": "test-arithmetic-v1",
        "rules": [
            {
                "tier": 1,
                "approved_kinds": ["bvn"],
                "require_contact_verified": False,
                "per_transfer_ngn": "60.00",
                "daily_ngn": "100.00",
            },
            {
                "tier": 2,
                "approved_kinds": ["bvn", "nin"],
                "require_contact_verified": False,
                "per_transfer_ngn": "100.00",
                "daily_ngn": "200.00",
            },
            {
                "tier": 3,
                "approved_kinds": ["bvn", "nin"],
                "require_contact_verified": True,
                "per_transfer_ngn": "200.00",
                "daily_ngn": "400.00",
            },
        ],
    }


@pytest.fixture
def demo_policy(demo_policy_data):
    return DemoTierPolicy.model_validate(demo_policy_data)


@pytest.fixture
def settings() -> Settings:
    return Settings(
        _env_file=None,
        environment="test",
        database_url="postgresql+psycopg://test:test-password@127.0.0.1:55432/credify_test",
        redis_url="redis://127.0.0.1:56379/15",
    )


@pytest.fixture
def client(settings, monkeypatch):
    engine = MagicMock()
    connection = engine.connect.return_value.__enter__.return_value
    connection.scalars.return_value = [SCHEMA_REVISION]
    redis = MagicMock()
    redis.ping.return_value = True
    monkeypatch.setattr("app.main.build_engine", lambda settings: engine)
    monkeypatch.setattr("app.main.build_redis", lambda settings: redis)
    with TestClient(create_app(settings)) as client:
        yield client
    engine.dispose.assert_called_once()
    redis.close.assert_called_once()


@pytest.fixture
def log_output(client, monkeypatch):
    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    handler.setFormatter(JsonFormatter())
    monkeypatch.setattr(logging.getLogger("credify"), "handlers", [handler])
    return stream
