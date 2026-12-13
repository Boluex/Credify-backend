from datetime import UTC, datetime, time
from decimal import Decimal
from uuid import uuid4

import pytest

from app.modules.shield.models import ShieldSettings
from app.modules.shield.rules import evaluate_configured_rules, large_amount, within_local_hours


@pytest.mark.parametrize(
    ("hour_utc", "expected"),
    [
        (20, False),  # 21:00 Lagos, before start.
        (21, True),  # 22:00 Lagos, inclusive start.
        (23, True),  # Midnight Lagos.
        (4, True),  # 05:00 Lagos.
        (5, False),  # 06:00 Lagos, exclusive end.
    ],
)
def test_night_guard_crosses_lagos_midnight(hour_utc, expected):
    now = datetime(2026, 12, 13, hour_utc, tzinfo=UTC)
    assert within_local_hours(now, time(22), time(6)) is expected


def test_night_guard_same_day_and_invalid_times():
    assert within_local_hours(datetime(2026, 12, 13, 9, tzinfo=UTC), time(10), time(12))
    assert not within_local_hours(datetime(2026, 12, 13, 11, tzinfo=UTC), time(10), time(12))
    with pytest.raises(ValueError):
        within_local_hours(datetime(2026, 12, 13), time(22), time(6))
    with pytest.raises(ValueError):
        within_local_hours(datetime.now(UTC), time(10), time(10))


def test_large_amount_threshold_is_inclusive_and_exact():
    assert not large_amount(Decimal("9.99"), Decimal("10.00"))
    assert large_amount(Decimal("10.00"), Decimal("10.00"))
    assert large_amount(Decimal("10.01"), Decimal("10.00"))
    with pytest.raises(ValueError):
        large_amount(Decimal("NaN"), Decimal("10.00"))


def test_rule_signals_are_explainable_and_unavailable_controls_stay_visible():
    settings = ShieldSettings(
        user_id=uuid4(),
        night_guard_enabled=True,
        night_start_local=time(22),
        night_end_local=time(6),
        large_transaction_enabled=True,
        large_threshold_ngn=Decimal("10.00"),
        double_check_enabled=True,
    )
    signals = evaluate_configured_rules(
        settings, Decimal("10.00"), datetime(2026, 12, 13, 21, tzinfo=UTC)
    )
    assert [(signal.control, signal.status, signal.reason) for signal in signals] == [
        ("night_guard", "TRIGGERED", "inside_protected_hours"),
        ("large_transaction", "TRIGGERED", "at_or_above_threshold"),
        ("double_check", "UNAVAILABLE", "verification_not_implemented"),
    ]
