"""Verify that isolated MS07 service credentials issue the expected scoped JWTs."""

from __future__ import annotations

import argparse
import json
import ssl
import urllib.request
from pathlib import Path

import jwt


def get_json(url: str, *, body: bytes | None = None, context: ssl.SSLContext | None = None) -> dict:
    request = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=5, context=context) as response:
        return json.loads(response.read())


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--secret-directory", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--api-url", default="http://ms07-auth:8000")
    parser.add_argument("--authority-url", default="https://ms07-authority:8443")
    parser.add_argument("--ca-file", type=Path, required=True)
    args = parser.parse_args()
    manifest = json.loads(args.manifest.read_text(encoding="utf-8"))
    issuer = manifest["ms07_api"]
    jwks = get_json(f"{args.api_url}/.well-known/jwks.json")
    keys = {item["kid"]: jwt.PyJWK.from_dict(item, algorithm="RS256").key for item in jwks["keys"]}
    results = []
    for identity in manifest["identities"]:
        secret = (args.secret_directory / identity["secret_file"]).read_text(encoding="ascii").strip()
        payload = json.dumps({"client_id": identity["client_id"], "client_secret": secret}).encode("utf-8")
        if identity["token_endpoint"] == "authority":
            endpoint = f"{args.authority_url}/v1/internal/service-tokens"
            context = ssl.create_default_context(cafile=str(args.ca_file))
        else:
            endpoint = f"{args.api_url}/v1/auth/service-tokens"
            context = None
        response = get_json(endpoint, body=payload, context=context)
        token = response["access_token"]
        header = jwt.get_unverified_header(token)
        claims = jwt.decode(
            token,
            key=keys[header["kid"]],
            algorithms=["RS256"],
            audience=identity["audience"],
            issuer=issuer,
            options={
                "require": ["iss", "sub", "aud", "iat", "nbf", "exp", "permissions", "principal_type"],
                "strict_aud": True,
            },
        )
        permissions = sorted(claims["permissions"])
        if claims["principal_type"] != "service" or permissions != sorted(identity["scopes"]):
            raise ValueError(f"unexpected claims for {identity['client_id']}")
        if not 0 < response["expires_in"] <= 300:
            raise ValueError(f"unexpected token lifetime for {identity['client_id']}")
        results.append(
            {
                "client_id": identity["client_id"],
                "audience": identity["audience"],
                "permissions": permissions,
                "expires_in": response["expires_in"],
                "signature_verified": True,
            }
        )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps({"identity_checks": results}, indent=2), encoding="utf-8")
    print(f"Verified {len(results)} isolated service identities; no token or secret values were logged.")


if __name__ == "__main__":
    main()
