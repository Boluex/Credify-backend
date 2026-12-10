import secrets
from contextlib import contextmanager
from threading import BoundedSemaphore

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError

from app.core.errors import ApplicationError


class PasswordSecurity:
    def __init__(self):
        self.hasher = PasswordHasher()
        self.slots = BoundedSemaphore(4)
        self.dummy_hash = self.hasher.hash(secrets.token_urlsafe(32))

    @contextmanager
    def _slot(self):
        if not self.slots.acquire(timeout=2):
            raise ApplicationError(
                "authentication_busy", "Authentication is temporarily busy.", 503
            )
        try:
            yield
        finally:
            self.slots.release()

    def hash(self, password: str) -> str:
        with self._slot():
            return self.hasher.hash(password)

    def verify(self, password: str, stored_hash: str | None) -> bool:
        with self._slot():
            try:
                valid = self.hasher.verify(stored_hash or self.dummy_hash, password)
                return valid and stored_hash is not None
            except (VerificationError, InvalidHashError):
                return False

    def needs_rehash(self, stored_hash: str) -> bool:
        return self.hasher.check_needs_rehash(stored_hash)
