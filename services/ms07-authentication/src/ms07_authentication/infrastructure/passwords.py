"""Argon2id password adapter with bounded concurrent memory use."""

import secrets
from threading import BoundedSemaphore

from argon2 import PasswordHasher, Type
from argon2.exceptions import InvalidHashError, VerificationError


class ArgonPasswords:
    """Hash credentials and verify unknown identities against a dummy hash."""

    def __init__(self) -> None:
        self._argon = PasswordHasher(time_cost=3, memory_cost=65536, parallelism=1, type=Type.ID)
        self._slots = BoundedSemaphore(4)
        self._dummy = self.hash(secrets.token_urlsafe(32))

    def hash(self, password: str) -> str:
        """Create a salted Argon2id hash."""
        with self._slots:
            return self._argon.hash(password)

    def verify(self, encoded: str | None, password: str) -> bool:
        """Verify a password while keeping the missing-account path expensive."""
        try:
            with self._slots:
                return self._argon.verify(encoded or self._dummy, password) and encoded is not None
        except (VerificationError, InvalidHashError):
            return False

    def needs_rehash(self, encoded: str) -> bool:
        """Check whether an existing hash uses current parameters."""
        return self._argon.check_needs_rehash(encoded)
