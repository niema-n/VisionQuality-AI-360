# ruff: noqa: E501
"""L15C.3 T7 - the routing with the REAL detector and the REAL frozen anomaly models, in a throwaway container (no network, no
volumes written). Uses only TRAIN images of the anomaly datasets and the 40-image simulation pack: plumbing, not accuracy.

  docker run --rm --network none -v <repo>:/repo:ro -v <out>:/out --entrypoint python vq360-ms02:net8 /repo/services/ms02-computer-vision/tools/routing_isolated_check.py
"""
import io
import json
import sys
import time
from pathlib import Path
from types import SimpleNamespace

sys.path[:0] = ["/repo/services/ms02-computer-vision", "/repo/services/ms02-computer-vision/src", "/repo/services/ms02-computer-vision/benchmark"]
from fastapi.testclient import TestClient  # noqa: E402
from PIL import Image  # noqa: E402
from vq360_jwt_contract import PrincipalType  # noqa: E402

from ms02_vision.api import create_app  # noqa: E402
from ms02_vision.application import Vision  # noqa: E402
from ms02_vision.detection import OpenVinoDetector  # noqa: E402
from ms02_vision.model_store import ModelStore, configure_cpu  # noqa: E402
from ms02_vision.settings import Settings  # noqa: E402

REPO = Path("/repo")
configure_cpu(4)


class Verifier:
    def verify(self, token):
        return SimpleNamespace(kind=PrincipalType.USER, permissions={"inspections:create", "inspections:read"})


def png(path):
    out = io.BytesIO()
    Image.open(path).convert("RGB").save(out, "PNG")
    return out.getvalue()


settings = Settings(model_dir=REPO / "evidence/ms02-l09/models")
detector = OpenVinoDetector(REPO / "evidence/ms02-l15c2d/detector", 2)
vision = Vision(settings, ModelStore(settings.model_dir, 2))
headers = {"Authorization": "Bearer x", "Content-Type": "image/png"}
cases = []
pack = json.loads((REPO / "datasets/external/_simulation/pack/simulation_pack.json").read_text())
by_class = {}
for item in pack["images"]:
    by_class.setdefault(item["expected_class"], []).append(REPO / "datasets/external/_simulation/pack" / item["file"])
metal = sorted((REPO / "datasets/metal_nut/train/good").glob("*.png"))[:4]
screws = sorted((REPO / "datasets/screw/train/good").glob("*.png"))[:2]
plan = [("pack_bolt_undeclared", by_class["Bolt"][0], None), ("pack_washer_declared_washer", by_class["Washer"][0], "washer"),
        ("pack_nut_undeclared", by_class["Nut"][0], None), ("pack_nut_declared_metal_nut", by_class["Nut"][0], "metal_nut"),
        ("pack_screw_declared_screw", by_class["Screw"][0], "screw")]
plan += [(f"metal_nut_train_{i}_declared_metal_nut", p, "metal_nut") for i, p in enumerate(metal)] + [(f"metal_nut_train_{i}_undeclared", p, None) for i, p in enumerate(metal[:1])]
plan += [(f"screw_train_{i}_declared_screw", p, "screw") for i, p in enumerate(screws)]
with TestClient(create_app(settings, vision=vision, verifier=Verifier(), detector=detector), base_url="http://localhost") as api:
    for name, path, declared in plan:
        started = time.perf_counter()
        r = api.post("/v1/routings" + (f"?declared_product={declared}" if declared else ""), content=png(path), headers=headers)
        ms = (time.perf_counter() - started) * 1000
        body = r.json()
        cases.append({"case": name, "status": r.status_code, "ms": round(ms), "objects": body.get("objects"), "analysed": body.get("analysed"), "abstained": body.get("abstained"),
                      "conformity_claimed": body.get("conformity_claimed"), "items": [{k: i.get(k) for k in ("label", "confidence", "reason", "outcome", "product", "raw_score", "image_threshold", "qualification")} for i in body.get("items", [])[:4]]})
# The detector never says "Nut" on MVTec parts (it calls them Bolt: domain gap), so the analyse branch is exercised with the real
# anomaly models by routing hand-placed boxes (TRAIN images, plumbing only): what matters is that the gate, the crop and the model run.
from ms02_vision.routing import route_image  # noqa: E402

catalogue = {m["product"]: m for m in vision.catalogue()}
manual = []
for name, path, label, product in (("manual_metal_nut_train_declared_metal_nut", metal[0], "Nut", "metal_nut"), ("manual_metal_nut_train_declared_bottle", metal[0], "Nut", "bottle"),
                                   ("manual_screw_train_declared_screw", screws[0], "Screw", "screw")):
    image = Image.open(path).convert("RGB")
    w, h = image.size
    det = [{"label": label, "confidence": 0.9, "bbox_xyxy": (w * 0.1, h * 0.1, w * 0.9, h * 0.9)}]
    started = time.perf_counter()
    out = route_image(image, det, declared_product=product, catalogue=catalogue, analyze=lambda p, crop: vision.analyze(p, crop, False))
    manual.append({"case": name, "ms": round((time.perf_counter() - started) * 1000), "analysed": out["analysed"], "conformity_claimed": out["conformity_claimed"],
                   "item": {k: out["items"][0].get(k) for k in ("label", "reason", "outcome", "product", "raw_score", "image_threshold", "qualification", "model_decision")}})
summary = {"catalogue": {p: m["qualification"] for p, m in catalogue.items()}, "manual": manual, "cases": len(cases), "all_200": all(c["status"] == 200 for c in cases), "conformity_ever_claimed": any(c["conformity_claimed"] for c in cases),
           "reasons": sorted({i["reason"] for c in cases for i in c["items"]}), "outcomes": sorted({i["outcome"] for c in cases for i in c["items"]})}
Path("/out").mkdir(exist_ok=True)
Path("/out/routing_isolated_check.json").write_text(json.dumps({"summary": summary, "cases": cases}, indent=1))
print(json.dumps(summary)[:1800])
for c in cases:
    print(c["case"], c["status"], c["ms"], "obj", c["objects"], "analysed", c["analysed"], [(i["label"], i["reason"], i["outcome"]) for i in c["items"]][:3])
