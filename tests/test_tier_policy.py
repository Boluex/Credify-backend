import json
from datetime import datetime
from decimal import Decimal

import pytest
from pydantic import ValidationError

from app.core.config import Settings
from app.core.tier_policy import DemoTierPolicy, business_day, ngn_amount


@pytest.mark.parametrize(
    "value",
    [
        "0",
        "-1",
        "1.001",
        "NaN",
        "Infinity",
        "1e2",
        " 1",
        "+1",
        "1.",
        "10000000000000000",
        1,
        1.01,
        True,
        None,
        Decimal("NaN"),
        Decimal("0.001"),
        Decimal("Infinity"),
    ],
)
def test_exact_ngn_rejects_ambiguous_or_invalid_values(value):
    with pytest.raises(ValueError):
        ngn_amount(value)


@pytest.mark.parametrize(
    "value,expected",
    [
        ("0.01", "0.01"),
        ("1", "1.00"),
        ("01.10", "1.10"),
        (Decimal("9999999999999999.99"), "9999999999999999.99"),
    ],
)
def test_exact_ngn_preserves_boundary_values(value, expected):
    assert str(ngn_amount(value)) == expected


@pytest.mark.parametrize(
    "timestamp,expected",
    [
        ("2026-12-06T22:59:59.999999+00:00", "2026-12-06"),
        ("2026-12-06T23:00:00+00:00", "2026-12-07"),
        ("2026-12-07T00:00:00+01:00", "2026-12-07"),
        ("2026-12-31T23:00:00+00:00", "2027-01-01"),
    ],
)
def test_day_boundary_is_midnight_lagos(timestamp, expected):
    assert business_day(datetime.fromisoformat(timestamp)).isoformat() == expected


def test_naive_timestamp_is_rejected():
    with pytest.raises(ValueError):
        business_day(datetime(2026, 12, 6))


def test_default_is_disabled_and_enabled_missing_rules_fails():
    assert not DemoTierPolicy().enabled
    with pytest.raises(ValidationError):
        DemoTierPolicy(enabled=True)


@pytest.mark.parametrize(
    "change",
    [
        "missing_tier",
        "wrong_order",
        "float_cap",
        "numeric_cap",
        "no_evidence",
        "duplicate_evidence",
        "missing_contact_rule",
        "oversize_transfer",
        "lower_caps",
        "weaker_evidence",
        "weaker_contact",
        "unknown_field",
        "timezone",
        "currency",
        "non_boolean",
    ],
)
def test_invalid_policy_fails_validation(demo_policy_data, change):
    data = demo_policy_data
    first, second, third = data["rules"]
    if change == "missing_tier":
        data["rules"].pop()
    elif change == "wrong_order":
        data["rules"].reverse()
    elif change == "float_cap":
        first["daily_ngn"] = 100.00
    elif change == "numeric_cap":
        first["daily_ngn"] = 100
    elif change == "no_evidence":
        first["approved_kinds"] = []
    elif change == "duplicate_evidence":
        first["approved_kinds"] = ["bvn", "bvn"]
    elif change == "missing_contact_rule":
        first.pop("require_contact_verified")
    elif change == "oversize_transfer":
        first["per_transfer_ngn"] = "100.01"
    elif change == "lower_caps":
        second["daily_ngn"] = "90"
    elif change == "weaker_evidence":
        third["approved_kinds"] = ["nin"]
    elif change == "weaker_contact":
        first["require_contact_verified"] = True
    elif change == "unknown_field":
        first["trust_client_tier"] = True
    elif change == "timezone":
        data["timezone"] = "UTC"
    elif change == "currency":
        data["currency"] = "USD"
    elif change == "non_boolean":
        data["enabled"] = "true"
    with pytest.raises(ValidationError):
        DemoTierPolicy.model_validate(data)


def test_policy_digest_is_stable_and_changes_with_caps(demo_policy, demo_policy_data):
    assert (
        DemoTierPolicy.model_validate_json(demo_policy.model_dump_json()).digest
        == demo_policy.digest
    )
    demo_policy_data["rules"][2]["daily_ngn"] = "500"
    assert DemoTierPolicy.model_validate(demo_policy_data).digest != demo_policy.digest
    with pytest.raises(ValidationError):
        demo_policy.enabled = False


def test_environment_policy_load_and_startup_rejection(settings, demo_policy_data, monkeypatch):
    monkeypatch.setenv("CREDIFY_DEMO_TIER_POLICY", json.dumps(demo_policy_data))
    values = settings.model_dump(exclude={"demo_tier_policy"})
    configured = Settings(_env_file=None, **values)
    assert configured.demo_tier_policy.enabled
    assert str(configured.demo_tier_policy.rules[0].daily_ngn) == "100.00"
    monkeypatch.setenv("CREDIFY_DEMO_TIER_POLICY", '{"enabled":true}')
    with pytest.raises(ValidationError):
        Settings(_env_file=None, **values)
