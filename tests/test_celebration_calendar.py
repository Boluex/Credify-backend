from datetime import date

from app.modules.celebrations.calendar import upcoming_celebrations
from app.modules.celebrations.schemas import CelebrationEvents


def test_nigerian_2027_observances_and_unconfirmed_eid():
    events = CelebrationEvents(eid_al_adha=True, christmas=True)
    rows = upcoming_celebrations(events, None, None, date(2027, 1, 2))
    by_event = {row.event: row for row in rows}
    assert by_event["mothers_day"].date == date(2027, 3, 7)
    assert by_event["fathers_day"].date == date(2027, 6, 20)
    assert by_event["workers_day"].date == date(2027, 5, 1)
    assert by_event["christmas"].date == date(2027, 12, 25)
    assert by_event["new_year"].date == date(2028, 1, 1)
    assert by_event["eid_al_adha"].date is None
    assert by_event["eid_al_adha"].date_status == "pending_confirmation"
    assert "birthday" not in by_event


def test_birthday_waits_for_dob_and_leap_day():
    rows = upcoming_celebrations(CelebrationEvents(), 2, 29, date(2027, 1, 1))
    birthday = next(row for row in rows if row.event == "birthday")
    assert birthday.date == date(2028, 2, 29)
    assert birthday.today is False


def test_confirmed_eid_date_can_be_supplied_and_today_is_marked():
    rows = upcoming_celebrations(
        CelebrationEvents(eid_al_adha=True),
        None,
        None,
        date(2027, 5, 17),
        confirmed_eid_dates={2027: date(2027, 5, 17)},
    )
    eid = next(row for row in rows if row.event == "eid_al_adha")
    assert eid.date_status == "confirmed"
    assert eid.today is True
