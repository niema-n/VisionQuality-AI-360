"""Public verifier tests independent of PostgreSQL."""

from datetime import UTC, datetime
from uuid import uuid4

import jwt
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

from ms07_authentication.domain.errors import Unauthenticated
from ms07_authentication.domain.models import Audience, Principal, PrincipalType
from ms07_authentication.infrastructure.signing import SigningKeys
from ms07_authentication.jwt_contract import AccessTokenVerifier

ISSUER = "https://auth.example.test"


@pytest.fixture(scope="module")
def material(tmp_path_factory):
    root = tmp_path_factory.mktemp("jwt")
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    file = root / "signer.pem"
    file.write_bytes(key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption(),
    ))
    return key, SigningKeys(ISSUER, file)


def _claims():
    now = int(datetime.now(UTC).timestamp())
    return {
        "iss": ISSUER,
        "aud": Audience.AUTH.value,
        "sub": str(uuid4()),
        "jti": str(uuid4()),
        "sid": str(uuid4()),
        "iat": now,
        "nbf": now,
        "exp": now + 300,
        "principal_type": "user",
        "permissions": ["users:read"],
    }


@pytest.mark.parametrize(
    "case",
    [
        "expired", "future", "wrong-issuer", "wrong-audience", "audience-array", "forged", "algorithm", "unsigned",
        "unknown-kid", "missing-kid", "wrong-typ", "key-url", "missing-jti", "missing-sid", "string-date",
        "excessive-ttl", "foreign-permission", "duplicate-permission", "service-with-session", "invalid-subject",
    ],
)
def test_reject_invalid_access_claims(material, case):
    key, signing = material
    claims = _claims()
    headers = {"kid": signing.jwks["keys"][0]["kid"], "typ": "at+jwt"}
    algorithm = "RS256"
    match case:
        case "expired":
            claims.update(iat=claims["iat"] - 301, nbf=claims["nbf"] - 301, exp=claims["iat"] - 1)
        case "future":
            claims.update(iat=claims["iat"] + 60, nbf=claims["nbf"] + 60)
        case "wrong-issuer":
            claims["iss"] = "https://different.example.test"
        case "wrong-audience":
            claims["aud"] = Audience.DATASETS.value
        case "audience-array":
            claims["aud"] = [Audience.AUTH.value]
        case "forged":
            key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        case "algorithm":
            algorithm = "RS384"
        case "unsigned":
            algorithm = "none"
            key = None
        case "unknown-kid":
            headers["kid"] = "A" * 43
        case "missing-kid":
            del headers["kid"]
        case "wrong-typ":
            headers["typ"] = "JWT"
        case "key-url":
            headers["jku"] = "https://different.example.test/keys"
        case "missing-jti":
            del claims["jti"]
        case "missing-sid":
            del claims["sid"]
        case "string-date":
            claims["iat"] = str(claims["iat"])
        case "excessive-ttl":
            claims["exp"] += 1
        case "foreign-permission":
            claims["permissions"] = ["datasets:read"]
        case "duplicate-permission":
            claims["permissions"] = ["users:read", "users:read"]
        case "service-with-session":
            claims["principal_type"] = "service"
        case "invalid-subject":
            claims["sub"] = "not-a-uuid"
    token = jwt.encode(claims, key, algorithm=algorithm, headers=headers)
    verifier = AccessTokenVerifier.from_jwks(ISSUER, signing.jwks)
    with pytest.raises(Unauthenticated, match="Invalid access token"):
        verifier.verify(token, Audience.AUTH)


def test_previous_public_key_verifies_during_rotation(material, tmp_path):
    old_key, old_signer = material
    previous = tmp_path / "previous"
    previous.mkdir()
    (previous / "old.pem").write_bytes(old_key.public_key().public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo,
    ))
    new_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    new_file = tmp_path / "new.pem"
    new_file.write_bytes(new_key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption(),
    ))
    signing = SigningKeys(ISSUER, new_file, previous)
    assert len(signing.jwks["keys"]) == 2
    assert all(set(key) == {"kty", "n", "e", "kid", "use", "alg"} for key in signing.jwks["keys"])
    identity = Principal(uuid4(), PrincipalType.USER, Audience.AUTH, frozenset(), uuid4())
    token = old_signer.issue(identity, datetime.now(UTC), 60)
    assert signing.verifier.verify(token, Audience.AUTH) == identity
