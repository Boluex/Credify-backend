from datetime import date, timedelta
from typing import Literal

from pydantic import BaseModel

from app.modules.celebrations.schemas import CelebrationEvents

DateStatus = Literal["rule", "confirmed", "pending_confirmation"]


class UpcomingCelebration(BaseModel):
    event: str
    date: date | None
    date_status: DateStatus
    today: bool


def _easter(year: int) -> date:
    """Gregorian Easter (Meeus/Jones/Butcher algorithm)."""
    a = year % 19
    b = year // 100
    c = year % 100
    d = b // 4
    e = b % 4
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i = c // 4
    k = c % 4
    weekday_correction = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * weekday_correction) // 451
    month = (h + weekday_correction - 7 * m + 114) // 31
    day = ((h + weekday_correction - 7 * m + 114) % 31) + 1
    return date(year, month, day)


def _third_sunday_june(year: int) -> date:
    first = date(year, 6, 1)
    first_sunday = 1 + (6 - first.weekday()) % 7
    return date(year, 6, first_sunday + 14)


def _event_date(
    event: str, year: int, birthday_month: int | None, birthday_day: int | None
) -> date | None:
    if event == "mothers_day":
        return _easter(year) - timedelta(days=21)
    if event == "fathers_day":
        return _third_sunday_june(year)
    if event == "workers_day":
        return date(year, 5, 1)
    if event == "christmas":
        return date(year, 12, 25)
    if event == "new_year":
        return date(year, 1, 1)
    if event == "birthday" and birthday_month is not None and birthday_day is not None:
        try:
            return date(year, birthday_month, birthday_day)
        except ValueError:  # February 29 in a non-leap year
            return None
    return None


def upcoming_celebrations(
    events: CelebrationEvents,
    birthday_month: int | None,
    birthday_day: int | None,
    today: date,
    *,
    confirmed_eid_dates: dict[int, date] | None = None,
) -> list[UpcomingCelebration]:
    """Return one next occurrence per selected event; unconfirmed Eid has no date."""
    selected = events.model_dump()
    confirmed_eid_dates = confirmed_eid_dates or {}
    upcoming: list[UpcomingCelebration] = []
    for event, enabled in selected.items():
        if not enabled:
            continue
        if event == "eid_al_adha":
            confirmed = next(
                (
                    day
                    for year, day in sorted(confirmed_eid_dates.items())
                    if year >= today.year and day >= today
                ),
                None,
            )
            upcoming.append(
                UpcomingCelebration(
                    event=event,
                    date=confirmed,
                    date_status="confirmed" if confirmed else "pending_confirmation",
                    today=confirmed == today,
                )
            )
            continue
        for year in range(today.year, today.year + 5):
            day = _event_date(event, year, birthday_month, birthday_day)
            if day is not None and day >= today:
                upcoming.append(
                    UpcomingCelebration(
                        event=event, date=day, date_status="rule", today=day == today
                    )
                )
                break
    return sorted(upcoming, key=lambda item: (item.date is None, item.date or date.max))
