"""MS07's private signing adapter and public JWKS generation."""

import base64
import hashlib
import json
from datetime import datetime
from pathlib import Path
from uuid import uuid4

import jwt
from cryptography.hazmat.primitives.asymmetric.rsa import RSAPrivateKey, RSAPublicKey
from cryptography.hazmat.primitives.serialization import load_pem_private_key, load_pem_public_key

from ms07_authentication.domain.models import Principal
from ms07_authentication.jwt_contract import AccessTokenVerifier


def _public_jwk(key: RSAPublicKey) -> dict[str, str]:
    if key.key_size < 2048:
        raise ValueError("RS256 requires an RSA key of at least 2048 bits")
    encoded = jwt.algorithms.RSAAlgorithm.to_jwk(key, as_dict=True)
    jwk = {name: encoded[name] for name in ("e", "kty", "n")}
    # RFC 7638 thumbprint of the required public RSA JWK members.
    canonical = json.dumps(jwk, separators=(",", ":"), sort_keys=True)
    digest = hashlib.sha256(canonical.encode("ascii")).digest()
    return {**jwk, "kid": base64.urlsafe_b64encode(digest).decode("ascii").rstrip("="), "alg": "RS256", "use": "sig"}


class SigningKeys:
    """Load one private signing key and optional verification-only public keys."""

    def __init__(self, issuer: str, key_file: Path, previous_keys: Path | None = None) -> None:
        key = load_pem_private_key(key_file.read_bytes(), password=None)
        if not isinstance(key, RSAPrivateKey):
            raise ValueError("Signing key must be an RSA private key")
        self._key = key
        self._issuer = issuer
        active = _public_jwk(key.public_key())
        self._kid = active["kid"]
        keys = {self._kid: active}
        if previous_keys is not None:
            for file in sorted(previous_keys.iterdir()):
                if file.suffix == ".pem":
                    public = load_pem_public_key(file.read_bytes())
                    if not isinstance(public, RSAPublicKey):
                        raise ValueError("Previous keys must be RSA public keys")
                    jwk = _public_jwk(public)
                    keys[jwk["kid"]] = jwk
        self.jwks = {"keys": list(keys.values())}
        self.verifier = AccessTokenVerifier.from_jwks(issuer, self.jwks)

    def issue(self, principal: Principal, now: datetime, ttl: int) -> str:
        """Sign an access token with the active key."""
        issued = int(now.timestamp())
        claims = {
            "iss": self._issuer,
            "sub": str(principal.subject),
            "aud": principal.audience.value,
            "iat": issued,
            "nbf": issued,
            "exp": issued + ttl,
            "jti": str(uuid4()),
            "principal_type": principal.kind.value,
            "permissions": sorted(principal.permissions),
        }
        if principal.session_id is not None:
            claims["sid"] = str(principal.session_id)
        return jwt.encode(claims, self._key, algorithm="RS256", headers={"kid": self._kid, "typ": "at+jwt"})
