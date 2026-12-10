import pytest
from pydantic import ValidationError

from app.modules.identity.passwords import PasswordSecurity
from app.modules.identity.schemas import RegistrationRequest, normalize_contact


@pytest.mark.parametrize(
    "value,expected",
    [
        (" Person@Example.COM ", "person@example.com"),
        ("08031234567", "+2348031234567"),
        ("+2348031234567", "+2348031234567"),
    ],
)
def test_contact_normalization(value, expected):
    assert normalize_contact(value) == expected


@pytest.mark.parametrize("value", ["not-an-email", "12345", "+12025550123", "x\n@example.com"])
def test_invalid_contacts_are_rejected(value):
    with pytest.raises(ValueError):
        normalize_contact(value)


@pytest.mark.parametrize(
    "overrides",
    [
        {"password": "too short"},
        {"password": "a" * 129},
        {"password": "null\x00in a long password"},
        {"full_name": "Single"},
        {"full_name": "First\x00Last"},
        {"role": "admin"},
        {"tier": 3},
    ],
)
def test_registration_rejects_weak_or_privileged_input(overrides):
    data = {
        "full_name": "Synthetic Learner",
        "contact": "learner@example.com",
        "password": "a strong synthetic passphrase",
    }
    with pytest.raises(ValidationError):
        RegistrationRequest(**{**data, **overrides})


def test_password_hashing_and_missing_user_checks_are_real_argon2():
    passwords = PasswordSecurity()
    stored = passwords.hash("synthetic password for test")
    assert stored.startswith("$argon2id$")
    assert passwords.verify("synthetic password for test", stored)
    assert not passwords.verify("wrong password", stored)
    assert not passwords.verify("wrong password", None)
    assert not passwords.verify("wrong password", "corrupt stored hash")
