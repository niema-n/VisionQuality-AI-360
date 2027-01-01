"""Exercise the real MS03 catalogue API (real PostgreSQL, real JWT verification) in an isolated stack.

Run it inside an MS03 container attached to the isolated database network. It signs tokens with an
ephemeral key whose JWKS it serves on loopback, so no MS07 and no secret leaves the container. The
MS07 integration itself is qualified separately; this script proves the catalogue rules (reads,
RBAC, 404 handling, lineage) against the published parcours. It prints one JSON report.
"""

import base64
import hashlib
import json
import os
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, HTTPServer
from uuid import uuid4

import jwt
import uvicorn
from cryptography.hazmat.primitives.asymmetric import rsa

ISSUER = "http://127.0.0.1:18107"
KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
_PUBLIC = jwt.algorithms.RSAAlgorithm.to_jwk(KEY.public_key(), as_dict=True)
JWK = {name: _PUBLIC[name] for name in ("e", "kty", "n")}
KID = base64.urlsafe_b64encode(
    hashlib.sha256(json.dumps(JWK, sort_keys=True, separators=(",", ":")).encode("ascii")).digest()
).decode("ascii").rstrip("=")
JWKS = json.dumps({"keys": [{**JWK, "kid": KID, "use": "sig", "alg": "RS256"}]}).encode()


class _Jwks(BaseHTTPRequestHandler):
    def do_GET(self):  # noqa: N802
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(JWKS)

    def log_message(self, *_):
        pass


def token(permissions: list[str], *, audience: str = "vq360-ms03", lifetime: int = 60) -> str:
    now = int(time.time())
    claims = {"iss": ISSUER, "aud": audience, "sub": str(uuid4()), "jti": str(uuid4()), "iat": now, "nbf": now,
              "exp": now + lifetime, "principal_type": "user", "sid": str(uuid4()), "permissions": permissions}
    return jwt.encode(claims, KEY, algorithm="RS256", headers={"kid": KID, "typ": "at+jwt"})


def call(path: str, bearer: str | None = None) -> tuple[int, object]:
    request = urllib.request.Request(f"http://127.0.0.1:18000{path}")
    if bearer:
        request.add_header("Authorization", f"Bearer {bearer}")
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            return response.status, json.loads(response.read())
    except urllib.error.HTTPError as error:
        return error.code, None


def main() -> None:
    os.environ.update({"MS03_JWT_ISSUER": ISSUER, "MS03_JWKS_URL": f"{ISSUER}/.well-known/jwks.json"})
    threading.Thread(target=HTTPServer(("127.0.0.1", 18107), _Jwks).serve_forever, daemon=True).start()
    from ms03_data_engineering.api.app import create_app  # imported after the environment is set

    server = uvicorn.Server(uvicorn.Config(create_app(), host="127.0.0.1", port=18000, log_level="error"))
    threading.Thread(target=server.run, daemon=True).start()
    for _ in range(50):
        if server.started:
            break
        time.sleep(0.2)
    reader, other = token(["datasets:read"]), token(["datasets:write"])
    expected_dataset = os.environ["QUALIFY_DATASET"]
    expected_gold = os.environ["QUALIFY_GOLD"]
    checks: dict[str, object] = {}
    checks["no_token_401"] = call("/api/v1/catalogue")[0]
    checks["wrong_audience_401"] = call("/api/v1/catalogue", token(["datasets:read"], audience="vq360-ms99"))[0]
    checks["expired_401"] = call("/api/v1/catalogue", token(["datasets:read"], lifetime=-30))[0]
    checks["write_only_token_403"] = call("/api/v1/catalogue", other)[0]
    status, listing = call("/api/v1/catalogue", reader)
    checks["catalogue_200"] = status
    checks["catalogue_ids"] = [row["id"] for row in listing] if listing else []
    status, versions = call(f"/api/v1/catalogue/{expected_dataset}/versions", reader)
    checks["versions_200"] = status
    checks["versions"] = versions
    status, publications = call(f"/api/v1/catalogue/{expected_dataset}/versions/{expected_gold}/publications", reader)
    checks["publications_200"] = status
    checks["publications"] = [
        {"layer": row["layer"], "decision": row["quality"].get("decision"), "references": row["reference_count"]}
        for row in publications or []
    ]
    checks["unknown_dataset_404"] = call("/api/v1/catalogue/does-not-exist/versions", reader)[0]
    checks["unknown_version_404"] = call(f"/api/v1/catalogue/{expected_dataset}/versions/{'0' * 64}/publications", reader)[0]
    print(json.dumps(checks, sort_keys=True))


if __name__ == "__main__":
    main()
