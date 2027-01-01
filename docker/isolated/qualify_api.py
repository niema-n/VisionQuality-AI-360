"""Exercise real Docker services (isolated MS07 + MS02) over authenticated HTTP.

Adapted from the L09 qualification script. Configuration by environment variables so that it can run against an
isolated stack that never touches the main one: QA_AUTH, QA_VISION, QA_NEGATIVE, QA_AUTH_CONTAINER, QA_OUT,
QA_SECRETS. Reads frozen evidence read-only; writes only under QA_OUT."""

import argparse
import base64
import hashlib
import json
import math
import os
import secrets
import struct
import subprocess
import zlib
from pathlib import Path
from time import monotonic, perf_counter, sleep
from urllib.error import HTTPError
from urllib.request import ProxyHandler, Request, build_opener

ROOT = Path(__file__).resolve().parents[2]
EVIDENCE = ROOT / "evidence/ms02-l09"
OUT = Path(os.environ.get("QA_OUT", ROOT / "evidence/refactor-phase-b"))
AUTH = os.environ.get("QA_AUTH", "http://127.0.0.1:18107")
VISION = os.environ.get("QA_VISION", "http://127.0.0.1:18109")
NEGATIVE = os.environ.get("QA_NEGATIVE", "http://127.0.0.1:18119")
AUTH_CONTAINER = os.environ.get("QA_AUTH_CONTAINER", "vq360-iso-ms07-api-1")
CLIENTS = {
    "create": ("svc-iso-analysis", "vq360-ms02", ("inspections:read", "inspections:create")),
    "read": ("svc-iso-read", "vq360-ms02", ("inspections:read",)),
    "wrong": ("svc-iso-ms01", "vq360-ms01", ("inspections:read", "inspections:create")),
}
OPENER = build_opener(ProxyHandler({}))


def request(origin, path, *, data=None, token=None, media=None):
    headers = {}
    if token is not None:
        headers["Authorization"] = "Bearer " + token
    if media is not None:
        headers["Content-Type"] = media
    try:
        with OPENER.open(
            Request(origin + path, data=data, headers=headers), timeout=int(os.environ.get("QA_TIMEOUT", "180"))
        ) as response:
            return response.status, json.load(response)
    except HTTPError as exc:
        with exc:
            return exc.code, json.load(exc)


def check(response, status, code=None):
    actual, body = response
    assert actual == status, f"expected HTTP {status}, got {actual}"
    if code is not None:
        assert body.get("code") == code, f"expected error {code}, got {body.get('code')}"
    return body


class HumanTokens:
    """Tokens of existing human accounts (QA_HUMAN_PASSWORDS = directory of vq-<role>-password files).

    Used against a stack that must not receive new technical identities: create = operator on the vision audience,
    read = viewer (read-only), wrong = operator on another audience. Passwords are read from files, never printed."""

    ROLES = {
        "create": ("operator", "vq360-ms02"),
        "read": ("viewer", "vq360-ms02"),
        "wrong": ("operator", "vq360-ms01"),
    }

    def __init__(self):
        self._dir = Path(os.environ["QA_HUMAN_PASSWORDS"])
        self._cache = {}

    def get(self, name="create", fresh=False):
        deadline, token = self._cache.get(name, (0, None))
        if fresh or deadline < monotonic():
            user, audience = self.ROLES[name]
            body = json.dumps(
                {
                    "username": f"vq-{user}",
                    "password": (self._dir / f"vq-{user}-password").read_text().strip(),
                    "audience": audience,
                }
            ).encode("ascii")
            started = monotonic()
            payload = check(request(AUTH, "/v1/auth/login", data=body, media="application/json"), 200)
            token = payload["access_token"]
            self._cache[name] = (started + payload["expires_in"] - 3, token)
        return self._cache[name][1]


class Tokens:
    def __init__(self):
        secrets_dir = Path(os.environ.get("QA_SECRETS", OUT / "client-secrets"))
        secrets_dir.mkdir(parents=True, exist_ok=True)
        self._values = {}
        self._cache = {}
        for name, (username, audience, scopes) in CLIENTS.items():
            file = secrets_dir / f"{username}.txt"
            if not file.exists():
                file.write_text(secrets.token_urlsafe(48), encoding="ascii")
            self._values[name] = file.read_text(encoding="ascii")
            if self._issue(name)[0] != 200:
                flags = [part for scope in scopes for part in ("--scope", scope)]
                created = subprocess.run(
                    [
                        "docker",
                        "exec",
                        "-i",
                        AUTH_CONTAINER,
                        "ms07",
                        "provision-service",
                        username,
                        "--secret-file",
                        "/dev/stdin",
                        "--audience",
                        audience,
                        *flags,
                    ],
                    capture_output=True,
                    text=True,
                    input=self._values[name],
                )
                assert created.returncode == 0, f"unable to provision isolated test client {name}"

    def _issue(self, name):
        data = json.dumps({"client_id": CLIENTS[name][0], "client_secret": self._values[name]}).encode("ascii")
        return request(AUTH, "/v1/auth/service-tokens", data=data, media="application/json")

    def get(self, name="create", fresh=False):
        deadline, token = self._cache.get(name, (0, None))
        if fresh or deadline < monotonic():
            started = monotonic()
            payload = check(self._issue(name), 200)
            token = payload["access_token"]
            deadline = started + payload["expires_in"] - 3
            self._cache[name] = deadline, token
        return token


def analyze(product, data, token, *, visuals=False, origin=VISION):
    return request(
        origin,
        f"/v1/products/{product}/analyses?visuals={str(visuals).lower()}",
        data=data,
        token=token,
        media="image/png",
    )


def png(size, rgb=False):
    width, height = size
    signature = bytes.fromhex("89504e470d0a1a0a")

    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    header = struct.pack(">IIBBBBB", width, height, 8, 2 if rgb else 0, 0, 0, 0)
    compressed = zlib.compress((b"\x00" * (width * (3 if rgb else 1) + 1)) * height)
    return signature + chunk(b"IHDR", header) + chunk(b"IDAT", compressed) + chunk(b"IEND", b"")


def clip_percentile(values, q):
    values = sorted(values)
    position = (len(values) - 1) * q
    first, last = values[math.floor(position)], values[math.ceil(position)]
    return first + (position - math.floor(position)) * (last - first)


def inspect_visuals(result, dims):
    assert (result["width"], result["height"]) == dims
    assert result["localization"] == "available" and result["segmentation"] == "experimental"
    for name in ("heatmap_png_base64", "overlay_png_base64", "mask_png_base64"):
        raw = base64.b64decode(result[name], validate=True)
        assert raw[:8] == bytes.fromhex("89504e470d0a1a0a")
        assert struct.unpack(">II", raw[16:24]) == dims
    assert result["defect_type"] == "unknown" and result["business_severity"] == "undetermined"
    assert 0 <= result["geometry"]["affected_fraction"] <= 1


def verify_models(tokens, catalogue):
    freeze = json.loads((EVIDENCE / "models/frozen-l08.json").read_bytes())
    reports, examples = {}, {}
    for model in catalogue:
        product = model["product"]
        (entry,) = (
            row
            for row in freeze["runs"]
            if row["request"]["product"] == product and row["request"]["model"] == "patchcore"
        )
        assert model["l07_run_id"] == entry["run_id"] and model["image_threshold"] == entry["threshold"]
        assert model["pixel_threshold"] == entry["pixel_threshold"]
        assert model["model_version"] == entry["artifact_sha256"]["model.pt"]["sha256"]
        assert model["gold_version"] == entry["release"]["versions"]["gold"] and model["available"]
        l07 = ROOT / "evidence/ms04-l07"
        cohort_file = l07 / "cohorts" / product / "cohort.json"
        assert hashlib.sha256(cohort_file.read_bytes()).hexdigest() == entry["request"]["cohort_sha256"]
        rows = json.loads(cohort_file.read_bytes())["cohorts"]["validation"]
        (reference_file,) = (l07 / "runs" / product / "patchcore").glob(f"*/{entry['run_id']}/validation.json")
        content = reference_file.read_bytes()
        assert hashlib.sha256(content).hexdigest() == entry["artifact_sha256"]["validation.json"]["sha256"]
        reference = {row["image_id"]: row for row in json.loads(content)}
        items = []
        for row in rows:
            assert row["scientific_split"] == "validation" and row["label"] == "normal"
            data = (ROOT / "datasets" / product / row["relative_image_path"]).read_bytes()
            assert hashlib.sha256(data).hexdigest() == row["image_sha256"] and row["image_id"] in reference
            items.append((row, data))
        for _, data in items[:5]:
            check(analyze(product, data, tokens.get()), 200)
        timings, wall, deviations, alerts = [], [], [], []
        for row, data in items:
            token = tokens.get()
            started = perf_counter()
            result = check(analyze(product, data, token), 200)
            wall.append(1000 * (perf_counter() - started))
            timings.append(result["inference_ms"])
            expected = reference[row["image_id"]]
            deviations.append(abs(result["raw_score"] - expected["score"]))
            assert result["above_threshold"] == expected["alert"]
            alerts.append(result["above_threshold"])
            if product == "screw":
                assert result["decision"] == "human_review_required"
                assert result["qualification"] == "predictive_no_go"
        assert max(deviations) <= 1e-5
        if product == "screw":
            assert set(alerts) == {False, True}
        row, data = items[0]
        example = check(analyze(product, data, tokens.get(), visuals=True), 200)
        inspect_visuals(example, (row["width"], row["height"]))
        examples[product] = {"origin": row["image_id"], "score": example["raw_score"], "body": example}
        reports[product] = {
            "n": len(items),
            "max_score_error": max(deviations),
            "alert_agreement": len(items),
            "alerts": sum(alerts),
            "p50_ms": clip_percentile(timings, 0.50),
            "p95_ms": clip_percentile(timings, 0.95),
            "http_p95_ms": clip_percentile(wall, 0.95),
            "model_bytes": (EVIDENCE / "models" / f"{product}.pt").stat().st_size,
        }
        print(f"{product} {len(items)} validation rows matched", flush=True)
    bottle = examples["bottle"]["origin"]
    row = next(
        row
        for row in json.loads((ROOT / "evidence/ms04-l07/cohorts/bottle/cohort.json").read_bytes())["cohorts"][
            "validation"
        ]
        if row["image_id"] == bottle
    )
    data = (ROOT / "datasets/bottle" / row["relative_image_path"]).read_bytes()
    reloaded = check(analyze("bottle", data, tokens.get(), visuals=True), 200)
    original = examples["bottle"]["body"]
    assert all(reloaded[key] == original[key] for key in ("raw_score", "mask_png_base64", "heatmap_png_base64"))
    return reports, examples


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--negative-only", action="store_true")
    args = parser.parse_args()
    tokens = HumanTokens() if os.environ.get("QA_HUMAN_PASSWORDS") else Tokens()
    image = png((13, 7))
    started = perf_counter()
    if args.negative_only:
        check(request(NEGATIVE, "/health/live"), 200)
        check(request(NEGATIVE, "/health/ready"), 503, "models_not_ready")
        check(analyze("bottle", image, tokens.get(), origin=NEGATIVE), 503, "model_unavailable")
        check(analyze("metal_nut", image, tokens.get(), origin=NEGATIVE), 503, "model_unavailable")
        print("Missing and invalid model artifact: 503", flush=True)
        return

    check(request(VISION, "/health/live"), 200)
    check(request(VISION, "/health/ready"), 200)
    check(request(VISION, "/v1/models"), 401, "invalid_access_token")
    check(request(VISION, "/v1/models", token=tokens.get("wrong")), 401, "invalid_access_token")
    check(analyze("bottle", image, tokens.get("read")), 403, "insufficient_permissions")
    check(analyze("not_supported", image, tokens.get()), 404, "unknown_product")
    check(analyze("bottle", b"broken", tokens.get()), 422, "invalid_image")
    check(analyze("bottle", png((4097, 2)), tokens.get()), 413, "image_dimensions_exceeded")
    check(analyze("bottle", b"x" * (8 * 2**20 + 1), tokens.get()), 413, "image_too_large")
    check(
        request(VISION, "/v1/products/bottle/analyses", data=b"https://x", token=tokens.get(), media="text/plain"),
        415,
        "unsupported_media_type",
    )
    expired = tokens.get("read", fresh=True)
    catalogue = check(request(VISION, "/v1/models", token=expired), 200)
    assert {row["product"] for row in catalogue} == {"bottle", "metal_nut", "screw"}
    for product in ("bottle", "metal_nut", "screw"):
        synthetic = check(analyze(product, image, tokens.get(), visuals=True), 200)
        inspect_visuals(synthetic, (13, 7))
        assert synthetic["image_mode"] == "L"
    schema = check(request(VISION, "/openapi.json"), 200)
    post = schema["paths"]["/v1/products/{product}/analyses"]["post"]
    assert post["security"] == [{"HTTPBearer": []}] and "image/png" in post["requestBody"]["content"]
    written = OUT / "selected-examples"
    written.mkdir(parents=True, exist_ok=True)
    reports, examples = verify_models(tokens, catalogue)
    for product, example in examples.items():
        for label in ("heatmap", "overlay", "mask"):
            (written / f"{product}-{label}.png").write_bytes(
                base64.b64decode(
                    example["body"][f"{label}_png_base64"],
                )
            )
    if not os.environ.get("QA_SKIP_EXPIRY"):  # needs an MS07 with a 15 s access-token lifetime
        deadline = monotonic() + 20
        while True:
            status, _ = request(VISION, "/v1/models", token=expired)
            if status == 401:
                break
            assert status == 200 and monotonic() < deadline
            sleep(0.5)
    receipt = {
        "model_metrics": reports,
        "seconds": perf_counter() - started,
        "reload_exact": True,
        "checked_http": {
            "live": 200,
            "ready": 200,
            "missing": 401,
            "wrong_audience": 401,
            "expired": "skipped" if os.environ.get("QA_SKIP_EXPIRY") else 401,
            "scope": 403,
            "unknown_product": 404,
            "corrupt": 422,
            "size": 413,
            "oversize_dimensions": 413,
            "media": 415,
        },
    }
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "api-qualification.json").write_text(json.dumps(receipt, indent=2), encoding="utf-8")
    print("MS02 API qualification passed; 150 validation images, exact reload and JWT checks", flush=True)


if __name__ == "__main__":
    main()
