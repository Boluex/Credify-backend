import json
from datetime import date, timedelta
from uuid import uuid4

import pytest
from cryptography.fernet import Fernet, InvalidToken
from pydantic import SecretStr, ValidationError

from app.core.config import Settings
from app.core.errors import ApplicationError
from app.modules.kyc.crypto import KycCipher
from app.modules.kyc.schemas import CONSENT_VERSION, ReviewRequest, SubmissionRequest


@pytest.fixture
def synthetic_submission():
    return {
        "kind": "bvn",
        "identifier": "12345678901",
        "legal_name": "Synthetic Identity",
        "date_of_birth": "2000-01-02",
        "consent": True,
        "demo_data_only": True,
        "consent_version": CONSENT_VERSION,
    }


@pytest.mark.parametrize(
    "overrides",
    [
        {"identifier": "11111111111"},
        {"identifier": "123"},
        {"identifier": "1234567890x"},
        {"identifier": "١٢٣٤٥٦٧٨٩٠١"},
        {"identifier": 12345678901},
        {"legal_name": "  "},
        {"legal_name": "..."},
        {"legal_name": "Name\x00Invalid"},
        {"date_of_birth": "2000-02-30"},
        {"date_of_birth": "1899-01-01"},
        {"date_of_birth": (date.today() + timedelta(days=2)).isoformat()},
        {"date_of_birth": 946684800},
        {"date_of_birth": "02/01/2000"},
        {"consent": False},
        {"consent": 1},
        {"consent": "true"},
        {"demo_data_only": False},
        {"consent_version": "unapproved"},
        {"kind": "passport"},
        {"status": "VERIFIED"},
    ],
)
def test_invalid_or_unconsented_submission_is_rejected(synthetic_submission, overrides):
    with pytest.raises(ValidationError):
        SubmissionRequest(**{**synthetic_submission, **overrides})


def test_sensitive_request_repr_masks_identifiers_names_and_dates(synthetic_submission):
    request = SubmissionRequest(**synthetic_submission)
    rendered = repr(request)
    for field in ["identifier", "legal_name", "date_of_birth"]:
        assert synthetic_submission[field] not in rendered


@pytest.mark.parametrize(
    "overrides",
    [
        {"decision": "VERIFIED"},
        {"reason_code": "unreviewed free-text"},
        {"decision": "REJECTED", "reason_code": "demo_review_completed"},
        {"decision": "APPROVED_BY_ADMIN_FOR_DEMO", "reason_code": "incomplete_information"},
        {"expected_revision": True},
        {"expected_revision": 0},
    ],
)
def test_review_contract_rejects_fabricated_statuses_and_reasons(overrides):
    payload = {
        "expected_revision": 1,
        "decision": "APPROVED_BY_ADMIN_FOR_DEMO",
        "reason_code": "demo_review_completed",
    }
    with pytest.raises(ValidationError):
        ReviewRequest(**{**payload, **overrides})


def test_encryption_roundtrip_hides_plaintext_and_binds_record_context(synthetic_submission):
    cipher = KycCipher([SecretStr(Fernet.generate_key().decode())])
    record_id, owner_id = uuid4(), uuid4()
    request = SubmissionRequest(**synthetic_submission)
    token = cipher.encrypt(record_id, owner_id, request)
    for field in ["identifier", "legal_name", "date_of_birth"]:
        assert synthetic_submission[field].encode() not in token
    data = cipher.decrypt(record_id, owner_id, "bvn", token)
    assert data.identifier.get_secret_value() == synthetic_submission["identifier"]
    assert data.date_of_birth == date(2000, 1, 2)
    for args in [
        (uuid4(), owner_id, "bvn"),
        (record_id, uuid4(), "bvn"),
        (record_id, owner_id, "nin"),
    ]:
        with pytest.raises(ApplicationError) as exc:
            cipher.decrypt(*args, token)
        assert exc.value.code == "kyc_data_unavailable"


def test_corrupt_or_wrong_key_data_fails_without_plaintext(synthetic_submission):
    old = KycCipher([SecretStr(Fernet.generate_key().decode())])
    wrong = KycCipher([SecretStr(Fernet.generate_key().decode())])
    record_id, owner_id = uuid4(), uuid4()
    token = old.encrypt(record_id, owner_id, SubmissionRequest(**synthetic_submission))
    for cipher, value in [
        (wrong, token),
        (old, b"corrupt-ciphertext"),
        (old, token[:-5] + b"AAAAA"),
    ]:
        with pytest.raises(ApplicationError) as exc:
            cipher.decrypt(record_id, owner_id, "bvn", value)
        assert synthetic_submission["identifier"] not in str(exc.value)


def test_key_rotation_preserves_context_and_is_idempotent(synthetic_submission):
    old_key, new_key = Fernet.generate_key(), Fernet.generate_key()
    old = KycCipher([SecretStr(old_key.decode())])
    keyring = KycCipher([SecretStr(new_key.decode()), SecretStr(old_key.decode())])
    record_id, owner_id = uuid4(), uuid4()
    token = old.encrypt(record_id, owner_id, SubmissionRequest(**synthetic_submission))
    rotated = keyring.rotate(record_id, owner_id, "bvn", token)
    assert rotated is not None
    assert Fernet(new_key).decrypt(rotated)
    with pytest.raises(InvalidToken):
        Fernet(old_key).decrypt(rotated)
    assert keyring.rotate(record_id, owner_id, "bvn", rotated) is None
    assert (
        keyring.decrypt(record_id, owner_id, "bvn", rotated).identifier.get_secret_value()
        == synthetic_submission["identifier"]
    )


def test_enabled_collection_requires_valid_secret_configuration(settings):
    with pytest.raises(ValidationError):
        Settings(**{**settings.model_dump(), "kyc_enabled": True}, _env_file=None)
    with pytest.raises(ValidationError) as exc:
        Settings(
            **{**settings.model_dump(), "kyc_encryption_keys": ["private-key-sentinel"]},
            _env_file=None,
        )
    assert "private-key-sentinel" not in str(exc.value)
    secret = Fernet.generate_key().decode()
    configured = Settings(
        **{**settings.model_dump(), "kyc_enabled": True, "kyc_encryption_keys": [secret]},
        _env_file=None,
    )
    assert secret not in repr(configured) + configured.model_dump_json()
    assert json.loads(configured.model_dump_json())["kyc_encryption_keys"] == ["**********"]
