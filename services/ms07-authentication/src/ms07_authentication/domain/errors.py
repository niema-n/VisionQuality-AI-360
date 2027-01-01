"""Errors exposed by authentication use cases."""


class AuthError(Exception):
    """Base class for expected authentication and authorization failures."""


class Unauthenticated(AuthError):
    """Credentials or session are invalid."""


class Forbidden(AuthError):
    """The authenticated principal lacks the required permission."""


class NotFound(AuthError):
    """The requested resource is unavailable."""


class Conflict(AuthError):
    """The requested action would violate an account invariant."""


class RateLimited(AuthError):
    """Authentication attempts exceeded a fixed-window limit."""

    def __init__(self, retry_after: int) -> None:
        super().__init__("Too many authentication attempts")
        self.retry_after = retry_after
