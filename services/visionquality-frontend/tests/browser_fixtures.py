"""Regenerate the proof files that review_browser.py and rollback_browser.py read, against the isolated stack.

Run inside the gateway network namespace (l15c_stack.py fixtures), so the gateway certificate matches.
  review    archive one real inspection of a frozen product (no model is trained) and write its identifier
  rollback-state  read the MS04 registry for a product: models, deployment history and the model that is current
            (the weights route is not exposed by the gateway; their bytes are checked in the MLflow artifact volume)
  train     the one earlier PatchCore fit (same 20 synthetic images, other seed) that the rollback test expects to
            find, so that the product has the two model versions it approves, deploys and rolls back
  register-product  add a custom product to the MS04 catalogue (required before a Studio training is accepted)
  rollback  import a small synthetic dataset into the Data Studio as a release of a `qa_l15_*` product
            (a dataset release only: this script never starts a training)
Passwords are read from mounted files and never printed. Output: JSON proof files in the mounted /o folder.
"""

from __future__ import annotations

import argparse
import io
import json
import secrets
import ssl
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path

GATEWAY = "https://127.0.0.1:8443"
CONTEXT = ssl.create_default_context(cafile="/s/ca.pem")


def call(method, path, *, body=None, headers=None):
    request = urllib.request.Request(GATEWAY + path, data=body, headers=headers or {}, method=method)
    try:
        with urllib.request.urlopen(request, timeout=300, context=CONTEXT) as response:
            return response.status, json.loads(response.read() or b"null")
    except urllib.error.HTTPError as error:
        return error.code, error.read()[:300]


def token(user, audience):
    password = Path(f"/s/secrets/vq-{user}-password").read_text().strip()
    payload = json.dumps({"username": f"vq-{user}", "password": password, "audience": audience}).encode()
    status, pair = call("POST", "/ms07/v1/auth/login", body=payload, headers={"Content-Type": "application/json"})
    assert status == 200, f"login {user}/{audience} -> {status}"
    return pair["access_token"]


def synthetic_png():
    """A neutral 256 px calibration image: MS01 refuses the MVTec evaluation images of the frozen models."""
    from PIL import Image  # noqa: PLC0415 - available in the verification image only

    image = Image.new("RGB", (256, 256))
    pixels = image.load()
    for y in range(256):
        for x in range(256):
            base = 120 + (x + y) % 24
            pixels[x, y] = (base, base + 8, base + 12)
    data = io.BytesIO()
    image.save(data, "PNG")
    return data.getvalue()


def review(args):
    data = Path("/i/" + args.image).read_bytes() if args.image else synthetic_png()
    query = urllib.parse.urlencode({"product": args.product, "source": args.source})
    status, item = call(
        "POST",
        f"/ms01/v1/inspections?{query}",
        body=data,
        headers={
            "Authorization": "Bearer " + token(args.creator, "vq360-ms01"),
            "Content-Type": "image/png",
            "Idempotency-Key": "fixture-" + secrets.token_hex(8),
        },
    )
    assert status in (200, 201), f"inspection refused: {status} {item}"
    proof = {
        "inspection": item["id"],
        "source": args.source,
        "product": args.product,
        "image": args.image or "synthetic",
    }
    Path("/o/inspection-proof.json").write_text(json.dumps(proof, indent=2))
    print(json.dumps(proof))


def dataset_zip():
    from PIL import Image  # noqa: PLC0415 - available in the verification image only

    output = io.BytesIO()
    with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for group, directory in enumerate(
            ("train/normal", "validation/normal", "evaluation/normal", "evaluation/crack")
        ):
            for index in range(5):
                image = Image.new("RGB", (64, 64))
                pixels = image.load()
                for y in range(64):
                    for x in range(64):
                        base = 125 + (x + 3 * y + group * 7 + index * 11) % 24
                        defect = group == 3 and 29 < x < 35 and y > 15
                        pixels[x, y] = (8, 8, 12) if defect else (base, base + 8, base + 12)
                data = io.BytesIO()
                image.save(data, "JPEG", quality=95)
                archive.writestr(f"{directory}/frame_{index}.jpg", data.getvalue())
    return output.getvalue()


def raw_get(path, bearer):
    request = urllib.request.Request(GATEWAY + path, headers={"Authorization": "Bearer " + bearer})
    with urllib.request.urlopen(request, timeout=120, context=CONTEXT) as response:
        return response.read()


def rollback_state(args):
    bearer = token(args.user, "vq360-ms04")
    headers = {"Authorization": "Bearer " + bearer}
    _, models = call("GET", "/ms04/v1/models", headers=headers)
    mine = [m for m in models if m.get("product") == args.product]
    _, history = call("GET", f"/ms04/v1/deployments/experimental/{args.product}", headers=headers)
    status, resolution = call("GET", f"/ms04/v1/resolution/experimental/{args.product}", headers=headers)
    history, resolution = (x.decode("utf-8", "replace") if isinstance(x, bytes) else x for x in (history, resolution))
    state = {
        "product": args.product,
        "models": mine,
        "history": history,
        "resolution_status": status,
        "resolution": resolution,
    }
    current = history[0]["model_id"] if isinstance(history, list) and history else None
    state["current_model_id"] = current
    Path("/o/rollback-state-" + args.label + ".json").write_text(json.dumps(state, indent=2))
    print(json.dumps(state, indent=1)[:6000])


def register_product(code, user):
    """A custom product must be in the MS04 catalogue before the Studio accepts a training for it."""
    status, body = call(
        "POST",
        "/ms04/v1/products",
        body=json.dumps({"code": code, "name": "QA L15 synthetic product", "origin": "custom"}).encode(),
        headers={"Authorization": "Bearer " + token(user, "vq360-ms04"), "Content-Type": "application/json"},
    )
    assert status in (201, 409), f"product registration refused: {status} {body}"
    return status


def train(args):
    import time  # noqa: PLC0415

    headers = {
        "Authorization": "Bearer " + token(args.importer, "vq360-ms04"),
        "X-MS07-Authorization": "Bearer " + token(args.importer, "vq360-ms07"),
        "Content-Type": "application/json",
    }
    body = {"release": args.release, "size": 128, "seed": args.seed, "batch_size": 4, "coreset_sampling_ratio": 0.01}
    status, job = call("POST", "/studio/v1/trainings", body=json.dumps(body).encode(), headers=headers)
    assert status == 202, f"training refused: {status} {job}"
    for _ in range(120):
        time.sleep(5)
        _, jobs = call("GET", "/studio/v1/trainings", headers=headers)
        mine = next(j for j in jobs if j["id"] == job["id"])
        if mine["status"] in ("succeeded", "failed", "interrupted"):
            print(json.dumps({"id": mine["id"], "status": mine["status"], "seed": args.seed}))
            assert mine["status"] == "succeeded", mine
            return
    raise AssertionError("training did not finish in 10 minutes")


def register_only(args):
    print(json.dumps({"product": args.product, "status": register_product(args.product, args.importer)}))


def rollback(args):
    product = "qa_l15_" + secrets.token_hex(3)
    query = urllib.parse.urlencode({"product": product, "license_id": "QA synthetic fixture", "origin": "synthetic"})
    status, release = call(
        "POST",
        f"/studio/v1/releases?{query}",
        body=dataset_zip(),
        headers={
            "Authorization": "Bearer " + token(args.importer, "vq360-ms03"),
            "X-MS07-Authorization": "Bearer " + token(args.importer, "vq360-ms07"),
            "Content-Type": "application/zip",
        },
    )
    assert status == 201, f"release refused: {status} {release}"
    register_product(product, args.importer)
    proof = {"product_code": product, "release": release["version"], "splits": release.get("splits")}
    Path("/o/studio-proof.json").write_text(json.dumps(proof, indent=2))
    print(json.dumps(proof))


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    commands = parser.add_subparsers(dest="command", required=True)
    one = commands.add_parser("review")
    one.add_argument("--product", default="bottle")
    one.add_argument("--image", default="", help="a PNG below datasets/bottle/test; empty = synthetic image")
    one.add_argument("--creator", default="operator")
    one.add_argument("--source", default="operational", choices=["operational", "qualification"])
    three = commands.add_parser("rollback-state")
    three.add_argument("--product", required=True)
    three.add_argument("--label", default="now")
    three.add_argument("--user", default="quality")
    five = commands.add_parser("train")
    five.add_argument("--release", required=True)
    five.add_argument("--seed", type=int, default=42)
    five.add_argument("--importer", default="admin")
    four = commands.add_parser("register-product")
    four.add_argument("--product", required=True)
    four.add_argument("--importer", default="admin")
    two = commands.add_parser("rollback")
    two.add_argument("--importer", default="admin")
    args = parser.parse_args()
    {
        "review": review,
        "rollback": rollback,
        "rollback-state": rollback_state,
        "register-product": register_only,
        "train": train,
    }[args.command](args)


if __name__ == "__main__":
    main()
