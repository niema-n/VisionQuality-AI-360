# ruff: noqa: E501
"""Smoke journeys of the `demo` profile through the HTTPS gateway (run with docker/net4/net4.py run, same VQ360_* settings).

Checks what the profile promises: portal, authentication and RBAC, MS01 -> MS02 -> MS04 inspections with registry provenance
for Bottle and Metal Nut, Screw kept in human review, and honest unavailability of the services that the profile does not start.
"""

import io
import json
import sys
import uuid

sys.path.insert(0, "/g")
from gw import call, login  # noqa: E402
from PIL import Image  # noqa: E402

RESULTS = {}


def journey(name):
    def wrap(function):
        try:
            RESULTS[name] = {"pass": True, "detail": function()}
        except Exception as error:  # noqa: BLE001
            RESULTS[name] = {"pass": False, "detail": f"{type(error).__name__}: {error}"[:300]}
        return function

    return wrap


def fresh(path):
    image = Image.open(path).convert("RGB")
    image.putpixel((0, 0), (1, 2, 3))
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


@journey("portal_and_anonymous_refusals")
def _():
    status, page, _ = call("GET", "/")
    assert status == 200 and b'id="root"' in page.replace(b"'", b'"')
    refused = {p: call("GET", p)[0] for p in ("/ms01/v1/inspections", "/ms02/v1/models", "/ms04/v1/models")}
    assert set(refused.values()) == {401}, refused
    return refused


@journey("roles_and_audiences")
def _():
    out = {}
    for user in ("viewer", "operator", "quality", "ml", "admin"):
        token = login(user, "ms01")
        out[user] = call("GET", "/ms01/v1/inspections", token=token)[0]
    assert out == {"viewer": 200, "operator": 200, "quality": 200, "ml": 403, "admin": 200}, (
        out
    )  # ml_engineer has no inspection permission
    wrong = call("GET", "/ms04/v1/models", token=login("operator", "ms01"))[0]
    assert wrong == 401, wrong
    return {"roles": out, "wrong_audience": wrong}


@journey("inspections_with_registry_provenance_and_screw_restriction")
def _():
    token = login("operator", "ms01")
    out = {}
    for product, path, review in (
        ("bottle", "/ds/bottle/test/good/000.png", False),
        ("metal_nut", "/ds/metal_nut/test/good/001.png", False),
        ("screw", "/ds/screw/test/good/000.png", True),
    ):
        status, body, _ = call(
            "POST",
            f"/ms01/v1/inspections?product={product}&source=operational",
            raw=fresh(path),
            token=token,
            headers={"Content-Type": "image/png", "Idempotency-Key": str(uuid.uuid4())},
        )
        assert status in (200, 201), (product, status, str(body)[:150])
        result = body.get("result", body)
        assert (result["decision"] == "human_review_required") is review, result
        out[product] = {
            k: result.get(k) for k in ("decision", "qualification", "registry_name", "registry_version", "mode")
        }
        if not review:
            assert result["registry_name"] == f"vq360-{product}-patchcore" and result["registry_version"] == 1
    return out


@journey("registry_and_models")
def _():
    status, models, _ = call("GET", "/ms04/v1/models", token=login("ml", "ms04"))
    assert status == 200 and len(models) >= 9
    status, catalogue, _ = call("GET", "/ms02/v1/models", token=login("operator", "ms02"))
    assert status == 200 and {m["product"] for m in catalogue} >= {"bottle", "metal_nut", "screw"}
    return {"registry_versions": len(models), "ms02_models": len(catalogue)}


@journey("services_outside_the_profile_are_unavailable_not_faked")
def _():
    status, _, _ = call("GET", "/ms05/v1/kpis", token=login("quality", "ms01"))
    assert status in (401, 403, 502, 503, 504), status
    return {"ms05_kpis": status}


json.dump(RESULTS, open("/out/verify-demo.json", "w"), indent=1)
for key, value in RESULTS.items():
    print("PASS" if value["pass"] else "FAIL", key, json.dumps(value["detail"])[:300])
sys.exit(0 if all(v["pass"] for v in RESULTS.values()) else 1)
