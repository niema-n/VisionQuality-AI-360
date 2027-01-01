"""Synthetic MVTec-style fixtures. Real dataset images are never used or altered by these tests."""

from __future__ import annotations

import base64
import hashlib
import json
from dataclasses import dataclass
from pathlib import Path
from time import time
from uuid import uuid4

import jwt
import numpy as np
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from PIL import Image

SIZE = (16, 12)  # width, height


@dataclass(frozen=True)
class TestIssuer:
    """Issue short-lived synthetic access tokens for offline tests."""

    key: rsa.RSAPrivateKey
    jwk: dict[str, str]

    def token(
        self, *, claims: dict | None = None, headers: dict | None = None, algorithm: str = "RS256",
    ) -> str:
        issued = int(time())
        payload = {
            "iss": "http://127.0.0.1:8107", "aud": "vq360-ms03", "sub": str(uuid4()), "jti": str(uuid4()),
            "iat": issued, "nbf": issued, "exp": issued + 60, "principal_type": "user", "sid": str(uuid4()),
            "permissions": ["datasets:read"],
        }
        payload.update(claims or {})
        return jwt.encode(
            payload, None if algorithm == "none" else self.key, algorithm=algorithm,
            headers={"kid": self.jwk["kid"], "typ": "at+jwt", **(headers or {})},
        )


@pytest.fixture(scope="session")
def issuers():
    """Provide two ephemeral RSA keys to exercise selection and rotation."""
    authorities = []
    for _ in range(2):
        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        rsa_jwk = jwt.algorithms.RSAAlgorithm.to_jwk(key.public_key(), as_dict=True)
        jwk = {name: rsa_jwk[name] for name in ("e", "kty", "n")}
        canonical = json.dumps(jwk, sort_keys=True, separators=(",", ":")).encode("ascii")
        kid = base64.urlsafe_b64encode(hashlib.sha256(canonical).digest()).decode("ascii").rstrip("=")
        authorities.append(TestIssuer(key, {**jwk, "kid": kid, "use": "sig", "alg": "RS256"}))
    return tuple(authorities)


def save_image(path: Path, seed: int, size: tuple[int, int] = SIZE, mode: str = "RGB", fmt: str = "PNG") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    rng = np.random.default_rng(seed)
    w, h = size
    shape = (h, w, 3) if mode == "RGB" else (h, w)
    Image.fromarray(rng.integers(0, 256, shape, dtype=np.uint8), mode=mode).save(path, format=fmt)
    return path


def save_mask(path: Path, size: tuple[int, int] = SIZE, box: tuple[int, int, int, int] = (2, 2, 6, 5), value: int = 255) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    w, h = size
    arr = np.zeros((h, w), dtype=np.uint8)
    x0, y0, x1, y1 = box
    arr[y0:y1, x0:x1] = value
    Image.fromarray(arr, mode="L").save(path)
    return path


def tree_hashes(root: Path) -> dict[str, str]:
    return {p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(root.rglob("*")) if p.is_file()}


@pytest.fixture
def make_dataset(tmp_path: Path):
    """Build a valid mini dataset: 3 train/good, 2 test/good, 2 test/crack (+2 masks), licence, readme."""

    def _make() -> Path:
        root = tmp_path / "toy"
        for i in range(3):
            save_image(root / "train" / "good" / f"{i:03d}.png", seed=i)
        for i in range(2):
            save_image(root / "test" / "good" / f"{i:03d}.png", seed=100 + i)
            save_image(root / "test" / "crack" / f"{i:03d}.png", seed=200 + i)
            save_mask(root / "ground_truth" / "crack" / f"{i:03d}_mask.png")
        (root / "license.txt").write_text("CC BY-NC-SA 4.0 (synthetic)\n", encoding="utf-8")
        (root / "readme.txt").write_text("synthetic\n", encoding="utf-8")
        return root

    return _make


@pytest.fixture
def config_file(tmp_path: Path) -> Path:
    path = tmp_path / "cfg.json"
    path.write_text(json.dumps({
        "dataset_name": "toyset", "product_category": "widget", "mask_suffix": "_mask",
        "expected_counts": {"train/good": 3, "test/good": 2, "test/crack": 2, "ground_truth": 2},
        "previously_seen_demo": ["test/good/000.png", "test/crack/000.png"],
    }), encoding="utf-8")
    return path
