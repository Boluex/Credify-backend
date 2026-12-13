from datetime import UTC, datetime
from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database.models import OutboxEvent
from app.modules.shield.models import ShieldSettings
from app.modules.shield.rules import evaluate_configured_rules

pytestmark = pytest.mark.integration

CONTROLS = {
    "night_guard_enabled": False,
    "large_transaction_enabled": False,
    "double_check_enabled": False,
    "location_guard_enabled": False,
    "scam_alert_enabled": False,
    "adaptive_enabled": False,
}
EMPTY_CONFIG = {
    "night_start_local": None,
    "night_end_local": None,
    "large_threshold_ngn": None,
}


def _login(api, payload):
    created = api.post("/api/v1/auth/register", json=payload)
    assert created.status_code == 201
    logged_in = api.post(
        "/api/v1/auth/login",
        json={"contact": payload["contact"], "password": payload["password"]},
    )
    assert logged_in.status_code == 200
    return created.json()["id"], {"Authorization": f"Bearer {logged_in.json()['access_token']}"}


def test_shield_settings_are_owned_audited_and_require_password(identity_api):
    api, payload, engine, stream = identity_api
    owner_id, headers = _login(api, payload)
    other = {**payload, "contact": f"other-{uuid4().hex}@example.com"}
    _, other_headers = _login(api, other)
    route = "/api/v1/me/shield"
    assert api.get(route, headers=headers).json() == {
        **CONTROLS,
        **EMPTY_CONFIG,
        "updated_at": None,
    }

    bad = api.put(route, headers=headers, json={**CONTROLS, "password": "wrong"})
    assert bad.status_code == 401
    assert (
        api.put(route, headers=headers, json={"password": payload["password"]}).status_code == 422
    )
    with Session(engine) as session:
        assert session.get(ShieldSettings, owner_id) is None

    changed = api.put(
        route,
        headers=headers,
        json={
            **CONTROLS,
            "night_guard_enabled": True,
            "night_start_local": "22:00",
            "night_end_local": "06:00",
            "password": payload["password"],
        },
    )
    assert changed.status_code == 200
    assert changed.json()["night_guard_enabled"] is True
    assert changed.json()["night_start_local"] == "22:00:00"
    assert changed.json()["night_end_local"] == "06:00:00"
    assert changed.json()["updated_at"] is not None
    assert api.get(route, headers=other_headers).json() == {
        **CONTROLS,
        **EMPTY_CONFIG,
        "updated_at": None,
    }
    with Session(engine) as session:
        assert session.get(ShieldSettings, owner_id).night_guard_enabled is True
        events = list(
            session.scalars(
                select(OutboxEvent).where(
                    OutboxEvent.event_type == "security.shield_settings_changed"
                )
            )
        )
        assert len(events) == 1
        assert events[0].payload == {"enabled_controls": ["night_guard_enabled"]}
    assert payload["password"] not in stream.getvalue()


@pytest.mark.parametrize(
    "change",
    [
        {"night_guard_enabled": True},
        {"night_guard_enabled": True, "night_start_local": "08:00", "night_end_local": "08:00"},
        {"night_guard_enabled": True, "night_start_local": "23:00Z", "night_end_local": "06:00"},
        {"large_transaction_enabled": True},
        {"large_transaction_enabled": True, "large_threshold_ngn": 10.0},
        {"large_transaction_enabled": True, "large_threshold_ngn": "0.00"},
    ],
)
def test_shield_settings_reject_invalid_rule_configuration(identity_api, change):
    api, payload, engine, _ = identity_api
    owner_id, headers = _login(api, payload)
    response = api.put(
        "/api/v1/me/shield",
        headers=headers,
        json={**CONTROLS, **change, "password": payload["password"]},
    )
    assert response.status_code == 422
    with Session(engine) as session:
        assert session.get(ShieldSettings, owner_id) is None


def test_large_threshold_round_trips_exactly_and_evaluates_from_database(identity_api):
    api, payload, engine, _ = identity_api
    owner_id, headers = _login(api, payload)
    configured = api.put(
        "/api/v1/me/shield",
        headers=headers,
        json={
            **CONTROLS,
            "large_transaction_enabled": True,
            "large_threshold_ngn": "1234.56",
            "password": payload["password"],
        },
    )
    assert configured.status_code == 200
    assert configured.json()["large_threshold_ngn"] == "1234.56"
    assert api.get("/api/v1/me/shield", headers=headers).json()["large_threshold_ngn"] == "1234.56"
    with Session(engine) as session:
        stored = session.get(ShieldSettings, owner_id)
        assert stored.large_threshold_ngn == Decimal("1234.56")
        signals = evaluate_configured_rules(
            stored, Decimal("1234.56"), datetime(2026, 12, 13, tzinfo=UTC)
        )
        assert [(signal.status, signal.reason) for signal in signals] == [
            ("TRIGGERED", "at_or_above_threshold")
        ]
