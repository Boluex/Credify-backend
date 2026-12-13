from datetime import UTC, datetime, timedelta
from io import BytesIO
from uuid import UUID, uuid4

import pytest
from PIL import Image
from sqlalchemy.orm import Session

from app.modules.identity.models import User
from app.modules.liveness.model_manifest import DEST, valid
from app.modules.liveness.models import LivenessAttempt
from app.modules.liveness.provider import Assessment

pytestmark = pytest.mark.integration


def _login(api, payload):
    created = api.post("/api/v1/auth/register", json=payload)
    assert created.status_code == 201
    response = api.post(
        "/api/v1/auth/login",
        json={"contact": payload["contact"], "password": payload["password"]},
    )
    assert response.status_code == 200
    return created.json()["id"], {"Authorization": f"Bearer {response.json()['access_token']}"}


def _jpeg():
    stream = BytesIO()
    Image.new("RGB", (640, 480), "white").save(stream, format="JPEG")
    return stream.getvalue()


class FakeLiveProvider:
    def assess(self, capture):
        return Assessment("LIVE_LIKELY", "passive_check")


class FailedProvider:
    def assess(self, capture):
        raise RuntimeError("simulated provider failure")


def test_attempt_is_owner_scoped_single_use_and_not_identity_verified(identity_api):
    api, payload, engine, logs = identity_api
    owner_id, headers = _login(api, payload)
    other = {**payload, "contact": f"other-{uuid4().hex}@example.com"}
    _, other_headers = _login(api, other)
    created = api.post("/api/v1/liveness/attempts", headers=headers)
    assert created.status_code == 201
    attempt = created.json()
    route = f"/api/v1/liveness/attempts/{attempt['id']}"
    assert attempt["identity_verified"] is False
    assert api.get(route, headers=other_headers).status_code == 404
    assert (
        api.post(
            f"{route}/capture",
            headers={**other_headers, "Content-Type": "image/jpeg"},
            content=_jpeg(),
        ).status_code
        == 404
    )
    api.app.state.liveness_provider = FakeLiveProvider()
    image = _jpeg()
    assessed = api.post(
        f"{route}/capture", headers={**headers, "Content-Type": "image/jpeg"}, content=image
    )
    assert assessed.status_code == 200
    assert assessed.json()["status"] == "LIVE_LIKELY"
    assert assessed.json()["account_holder_authenticated"] is False
    assert (
        api.post(
            f"{route}/capture", headers={**headers, "Content-Type": "image/jpeg"}, content=image
        ).status_code
        == 409
    )
    assert api.get(route, headers=other_headers).status_code == 404
    with Session(engine) as session:
        row = session.get(LivenessAttempt, UUID(attempt["id"]))
        user = session.get(User, UUID(owner_id))
        assert row.status == "LIVE_LIKELY"
        assert user.tier == 0
        assert not hasattr(row, "capture")
    assert image.decode("latin1") not in logs.getvalue()


def test_expiry_bad_media_and_unavailable_provider_fail_closed(identity_api):
    api, payload, engine, _ = identity_api
    _, headers = _login(api, payload)
    route = "/api/v1/liveness/attempts"
    created = api.post(route, headers=headers).json()["id"]
    capture = f"{route}/{created}/capture"
    assert (
        api.post(
            capture, headers={**headers, "Content-Type": "image/jpeg"}, content=b"invalid"
        ).status_code
        == 400
    )
    assert (
        api.post(
            capture,
            headers={**headers, "Content-Type": "image/jpeg"},
            content=b"x" * (2 * 1024 * 1024 + 1),
        ).status_code
        == 413
    )
    assert api.get(f"{route}/{created}", headers=headers).json()["status"] == "PENDING"
    api.app.state.liveness_provider = FailedProvider()
    assessed = api.post(capture, headers={**headers, "Content-Type": "image/jpeg"}, content=_jpeg())
    assert assessed.status_code == 200
    assert assessed.json()["status"] == "INCONCLUSIVE"
    assert assessed.json()["reason"] == "assessment_unavailable"
    expired = api.post(route, headers=headers).json()["id"]
    with Session(engine) as session, session.begin():
        session.get(LivenessAttempt, UUID(expired)).expires_at = datetime.now(UTC) - timedelta(
            seconds=1
        )
    expired_capture = api.post(
        f"{route}/{expired}/capture",
        headers={**headers, "Content-Type": "image/jpeg"},
        content=_jpeg(),
    )
    assert expired_capture.status_code == 409
    assert api.get(f"{route}/{expired}", headers=headers).json()["status"] == "EXPIRED"


@pytest.mark.skipif(not valid(DEST), reason="Run scripts/init_liveness_model.py first")
def test_real_model_blank_capture_stays_inconclusive(identity_api):
    api, payload, _, _ = identity_api
    _, headers = _login(api, payload)
    attempt_id = api.post("/api/v1/liveness/attempts", headers=headers).json()["id"]
    result = api.post(
        f"/api/v1/liveness/attempts/{attempt_id}/capture",
        headers={**headers, "Content-Type": "image/jpeg"},
        content=_jpeg(),
    )
    assert result.status_code == 200
    assert result.json()["status"] == "INCONCLUSIVE"
    assert result.json()["reason"] == "one_visible_face_required"


def test_capture_expiring_during_inference_cannot_pass(identity_api):
    api, payload, engine, _ = identity_api
    _, headers = _login(api, payload)
    attempt_id = api.post("/api/v1/liveness/attempts", headers=headers).json()["id"]

    class ExpiringProvider:
        def assess(self, capture):
            with Session(engine) as session, session.begin():
                row = session.get(LivenessAttempt, UUID(attempt_id))
                row.expires_at = datetime.now(UTC) - timedelta(seconds=1)
            return Assessment("LIVE_LIKELY", "passive_check")

    api.app.state.liveness_provider = ExpiringProvider()
    route = f"/api/v1/liveness/attempts/{attempt_id}"
    result = api.post(
        f"{route}/capture",
        headers={**headers, "Content-Type": "image/jpeg"},
        content=_jpeg(),
    )
    assert result.status_code == 200
    assert result.json()["status"] == "INCONCLUSIVE"
    assert result.json()["reason"] == "challenge_expired"
    assert (
        api.post(
            f"{route}/capture",
            headers={**headers, "Content-Type": "image/jpeg"},
            content=_jpeg(),
        ).status_code
        == 409
    )
