"""MS07 adapter for the shared public access-token verifier."""

from vq360_jwt_contract import AccessTokenVerifier as PublicAccessTokenVerifier
from vq360_jwt_contract import Audience, InvalidAccessToken, Principal

from ms07_authentication.domain.errors import Unauthenticated


class AccessTokenVerifier(PublicAccessTokenVerifier):
    """Translate shared token validation errors to the MS07 domain error."""

    def verify(self, token: str, audience: Audience) -> Principal:
        """Verify an MS07-issued token for the configured audience."""
        try:
            return super().verify(token, audience)
        except InvalidAccessToken:
            raise Unauthenticated("Invalid access token") from None
