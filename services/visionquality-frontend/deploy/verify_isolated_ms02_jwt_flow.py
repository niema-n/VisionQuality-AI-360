"""Exercise a scoped MS01-to-MS02 service token over the isolated HTTPS gateway."""

from __future__ import annotations

import argparse
import json
import ssl
import struct
import urllib.request
import zlib
from pathlib import Path


def tiny_rgb_png() -> bytes:
    def chunk(kind: bytes, data: bytes) -> bytes:
        content = kind + data
        return struct.pack(">I", len(data)) + content + struct.pack(">I", zlib.crc32(content) & 0xFFFFFFFF)

    header = struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0)
    pixels = zlib.compress(b"\x00\x80\x80\x80")
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", pixels) + chunk(b"IEND", b"")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--service-secret", type=Path, required=True)
    parser.add_argument("--gateway-ca", type=Path, required=True)
    parser.add_argument("--ms07-origin", default="http://127.0.0.1:9234")
    parser.add_argument("--gateway-origin", default="https://127.0.0.1:9543")
    args = parser.parse_args()
    secret = args.service_secret.read_text(encoding="ascii").strip()
    token_body = json.dumps({"client_id": "svc-ms01-vision", "client_secret": secret}).encode()
    context = ssl.create_default_context(cafile=str(args.gateway_ca))
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), urllib.request.HTTPSHandler(context=context))
    token_request = urllib.request.Request(
        f"{args.ms07_origin}/v1/auth/service-tokens",
        data=token_body,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with opener.open(token_request, timeout=8) as response:
        token = json.loads(response.read())
    if token.get("token_type") != "Bearer" or not 0 < token.get("expires_in", 0) <= 300:
        raise ValueError("MS07 returned an invalid service token response")
    analysis_request = urllib.request.Request(
        f"{args.gateway_origin}/ms02/v1/products/bottle/analyses?visuals=false",
        data=tiny_rgb_png(),
        headers={"Authorization": f"Bearer {token['access_token']}", "Content-Type": "image/png"},
        method="POST",
    )
    with opener.open(analysis_request, timeout=30) as response:
        result = json.loads(response.read())
        if response.status != 200 or result.get("product") != "bottle" or not result.get("model_version"):
            raise ValueError("MS02 did not accept the isolated service JWT for the synthetic smoke request")
    print("MS07 issued a scoped service JWT; MS02 accepted it through CA-verified HTTPS. Synthetic smoke only.")


if __name__ == "__main__":
    main()
