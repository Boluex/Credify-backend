from uuid import uuid4

import pytest
from sqlalchemy.orm import Session

from app.modules.celebrations.models import CelebrationPreferences
from app.modules.celebrations.service import clear_birthday_from_kyc, set_birthday_from_kyc

pytestmark = pytest.mark.integration


def _register_and_login(api, payload):
    created = api.post("/api/v1/auth/register", json=payload)
    assert created.status_code == 201
    logged_in = api.post(
        "/api/v1/auth/login",
        json={"contact": payload["contact"], "password": payload["password"]},
    )
    assert logged_in.status_code == 200
    return created.json()["id"], {"Authorization": f"Bearer {logged_in.json()['access_token']}"}


def test_preferences_default_save_and_owner_scope(identity_api):
    api, payload, engine, _ = identity_api
    owner_id, headers = _register_and_login(api, payload)
    other_payload = {**payload, "contact": f"celebration-{uuid4().hex}@example.com"}
    _, other_headers = _register_and_login(api, other_payload)
    route = "/api/v1/me/celebrations"

    assert api.get(route).status_code == 401
    defaults = api.get(route, headers=headers)
    assert defaults.status_code == 200
    assert defaults.json() == {
        "events": {
            "mothers_day": True,
            "fathers_day": True,
            "workers_day": True,
            "christmas": False,
            "eid_al_adha": False,
            "new_year": True,
            "birthday": True,
        },
        "onboarding_completed": False,
        "birthday_month": None,
        "birthday_day": None,
        "birthday_source": None,
    }
    assert api.get(route, headers=other_headers).json() == defaults.json()
    upcoming = api.get(f"{route}/upcoming", headers=headers)
    assert upcoming.status_code == 200
    assert all(item["event"] != "birthday" for item in upcoming.json())
    changed_events = {**defaults.json()["events"], "christmas": True, "birthday": False}
    changed = api.put(
        route,
        headers=headers,
        json={"events": changed_events, "onboarding_completed": True},
    )
    assert changed.status_code == 200
    assert changed.json()["events"] == changed_events
    assert changed.json()["onboarding_completed"] is True
    assert api.get(route, headers=headers).json() == changed.json()
    assert api.get(route, headers=other_headers).json() == defaults.json()
    assert (
        api.put(
            route, headers=headers, json={"events": {"unknown": True}, "onboarding_completed": True}
        ).status_code
        == 422
    )
    with Session(engine) as session:
        row = session.get(CelebrationPreferences, owner_id)
        assert row is not None
        assert row.events == changed_events


def test_birthday_month_day_are_derived_and_erased(identity_api):
    from datetime import date

    api, payload, engine, _ = identity_api
    owner_id, headers = _register_and_login(api, payload)
    with Session(engine) as session, session.begin():
        set_birthday_from_kyc(session, owner_id, date(2000, 2, 29))
    result = api.get("/api/v1/me/celebrations", headers=headers)
    assert result.json()["birthday_month"] == 2
    assert result.json()["birthday_day"] == 29
    assert result.json()["birthday_source"] == "kyc"
    with Session(engine) as session, session.begin():
        clear_birthday_from_kyc(session, owner_id)
    result = api.get("/api/v1/me/celebrations", headers=headers)
    assert result.json()["birthday_month"] is None
    assert result.json()["birthday_day"] is None
    assert result.json()["birthday_source"] is None


def test_manual_reminder_birthday_can_be_saved_retained_and_cleared(identity_api):
    from datetime import date

    api, payload, engine, _ = identity_api
    owner_id, headers = _register_and_login(api, payload)
    route = "/api/v1/me/celebrations"
    base = api.get(route, headers=headers).json()
    body = {"events": base["events"], "onboarding_completed": True}
    assert api.put(route, headers=headers, json={**body, "birthday_month": 2}).status_code == 422
    assert (
        api.put(
            route, headers=headers, json={**body, "birthday_month": 2, "birthday_day": 30}
        ).status_code
        == 422
    )
    saved = api.put(route, headers=headers, json={**body, "birthday_month": 2, "birthday_day": 29})
    assert saved.status_code == 200
    assert saved.json()["birthday_source"] == "manual"
    assert saved.json()["birthday_month"] == 2
    assert api.put(route, headers=headers, json=body).json()["birthday_month"] == 2
    with Session(engine) as session, session.begin():
        set_birthday_from_kyc(session, owner_id, date(2001, 4, 5))
        clear_birthday_from_kyc(session, owner_id)
    assert api.get(route, headers=headers).json()["birthday_month"] == 2
    cleared = api.put(
        route, headers=headers, json={**body, "birthday_month": None, "birthday_day": None}
    )
    assert cleared.status_code == 200
    assert cleared.json()["birthday_month"] is None
    assert cleared.json()["birthday_source"] is None
