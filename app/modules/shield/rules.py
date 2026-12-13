from dataclasses import dataclass
from datetime import datetime, time
from decimal import Decimal

from app.core.tier_policy import LAGOS
from app.modules.shield.models import ShieldSettings


@dataclass(frozen=True)
class RuleSignal:
    control: str
    status: str
    reason: str


def within_local_hours(now: datetime, start: time, end: time) -> bool:
    """Start is inclusive, end exclusive; intervals may cross local midnight."""
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("An aware timestamp is required")
    if start.tzinfo is not None or end.tzinfo is not None or start == end:
        raise ValueError("Use distinct local times without offsets")
    local = now.astimezone(LAGOS).time().replace(tzinfo=None)
    if start < end:
        return start <= local < end
    return local >= start or local < end


def large_amount(amount: Decimal, threshold: Decimal) -> bool:
    if not amount.is_finite() or amount <= 0 or not threshold.is_finite() or threshold <= 0:
        raise ValueError("Use positive finite NGN amounts")
    return amount >= threshold


def evaluate_configured_rules(
    settings: ShieldSettings, amount: Decimal, now: datetime
) -> tuple[RuleSignal, ...]:
    """Explain configured signals; this result alone never authorizes a transfer."""
    signals: list[RuleSignal] = []
    if settings.night_guard_enabled:
        if settings.night_start_local is None or settings.night_end_local is None:
            signals.append(RuleSignal("night_guard", "UNCONFIGURED", "missing_local_hours"))
        elif within_local_hours(now, settings.night_start_local, settings.night_end_local):
            signals.append(RuleSignal("night_guard", "TRIGGERED", "inside_protected_hours"))
        else:
            signals.append(RuleSignal("night_guard", "CLEAR", "outside_protected_hours"))
    if settings.large_transaction_enabled:
        if settings.large_threshold_ngn is None:
            signals.append(RuleSignal("large_transaction", "UNCONFIGURED", "missing_ngn_threshold"))
        elif large_amount(amount, settings.large_threshold_ngn):
            signals.append(RuleSignal("large_transaction", "TRIGGERED", "at_or_above_threshold"))
        else:
            signals.append(RuleSignal("large_transaction", "CLEAR", "below_threshold"))
    for control in ("double_check", "location_guard", "scam_alert", "adaptive"):
        if getattr(settings, f"{control}_enabled"):
            signals.append(RuleSignal(control, "UNAVAILABLE", "verification_not_implemented"))
    return tuple(signals)
