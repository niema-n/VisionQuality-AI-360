# ruff: noqa: E501
"""L15C.3C T3 - the E2a Screw candidate loaded through MS02's own ModelStore/Vision in a throwaway container (offline, repo read-only).

The frozen L08 Screw model is never replaced: the candidate lives in a temporary directory, registered as a `diagnostic_only` spec
(qualification predictive_no_go, decision always human_review_required). Only the 82 DEV images are read: CONFIRM is never opened here.

  docker run --rm --network none -v <repo>:/repo:ro -v <out>:/out --entrypoint python vq360-ms02:net8 /repo/services/ms02-computer-vision/tools/e2a_ms02_check.py
"""
import base64
import hashlib
import json
import shutil
import sys
import tempfile
from pathlib import Path

sys.path[:0] = ["/repo/services/ms02-computer-vision", "/repo/services/ms02-computer-vision/src", "/repo/services/ms02-computer-vision/benchmark"]
import pandas as pd  # noqa: E402

from ms02_vision.application import Vision  # noqa: E402
from ms02_vision.domain import ModelSpec  # noqa: E402
from ms02_vision.model_store import ModelStore, configure_cpu  # noqa: E402
from ms02_vision.settings import Settings  # noqa: E402

REPO, OUT = Path("/repo"), Path("/out")
configure_cpu(4)
sha = lambda p: hashlib.sha256(Path(p).read_bytes()).hexdigest()  # noqa: E731
frozen_dir = REPO / "evidence/ms02-l09/models"
before = {p.name: sha(p) for p in sorted(frozen_dir.glob("*")) if p.is_file()}

e2a = REPO / "evidence/l15c3b/E2a"
lock = json.loads((REPO / "evidence/l15c3b/selection_lock.json").read_text(encoding="utf-8"))
result = json.loads((e2a / "result.json").read_text(encoding="utf-8"))
assert sha(e2a / "model.pt") == lock["model_sha256"] == result["model_sha256"]
tmp = Path(tempfile.mkdtemp())
shutil.copy(e2a / "model.pt", tmp / "screw.pt")
store = ModelStore(tmp, capacity=1)  # no frozen manifest here: the candidate is registered by hand, below
spec = ModelSpec("screw", lock["model_sha256"], "l15c3b-E2a", "gold-screw", lock["threshold"], None, int(result["parameters"]["size"]),
                 {k: result["parameters"][k] for k in ("backbone", "layers", "coreset_sampling_ratio", "neighbors")}, diagnostic_only=True)
store._specs["screw"] = spec  # noqa: SLF001 - isolated harness
vision = Vision(Settings(model_dir=tmp), store)

split = json.loads((REPO / "experiments/l15c3/screw_dev_confirm_split.json").read_text(encoding="utf-8"))
dev_ids = set(split["dev"])
gold = next((REPO / "evidence/ms03-l06/gold/mvtec_ad-screw").iterdir())
test = pd.read_parquet(gold / "test-official.parquet")
dev = test[test.image_id.isin(dev_ids)].sort_values("image_id")
assert len(dev) == 82 and not set(dev.image_id) & set(split["confirm"])
rows, diffs = [], []
(OUT / "overlays").mkdir(parents=True, exist_ok=True)
shown = dev.groupby("defect_type").head(1)
for r in dev.itertuples():
    raw = (REPO / "datasets/screw" / r.relative_image_path).read_bytes()
    out = vision.analyze("screw", raw, visuals=r.image_id in set(shown.image_id))
    expected = result["dev_scores"][r.image_id]
    diffs.append(abs(out["raw_score"] - expected))
    rows.append({"image_id": r.image_id, "label": r.label, "defect_type": r.defect_type, "score_ms02": out["raw_score"], "score_experiment": expected,
                 "decision": out["decision"], "qualification": out["qualification"], "above_threshold": out["above_threshold"], "inference_ms": round(out["inference_ms"], 1)})
    if out["overlay_png_base64"]:
        (OUT / "overlays" / f"{r.defect_type}_{r.image_id}.png").write_bytes(base64.b64decode(out["overlay_png_base64"]))
# --- HTTP layer: JWT checks and routing with abstention, the candidate being the only Screw model of this throwaway app
from types import SimpleNamespace  # noqa: E402

from fastapi.testclient import TestClient  # noqa: E402
from vq360_jwt_contract import InvalidAccessToken, PrincipalType  # noqa: E402

from ms02_vision.api import create_app  # noqa: E402
from ms02_vision.detection import OpenVinoDetector  # noqa: E402


class Verifier:
    def verify(self, token):
        if token not in {"read", "create"}:
            raise InvalidAccessToken()
        return SimpleNamespace(kind=PrincipalType.USER, permissions={f"inspections:{token}"})


anomalous = dev[dev.label == "anomalous"].iloc[0]
raw_png = (REPO / "datasets/screw" / anomalous.relative_image_path).read_bytes()
pack = json.loads((REPO / "datasets/external/_simulation/pack/simulation_pack.json").read_text())
screw_pack = next(i for i in pack["images"] if i["expected_class"] == "Screw")
pack_png = (REPO / "datasets/external/_simulation/pack" / screw_pack["file"])
from io import BytesIO  # noqa: E402

from PIL import Image  # noqa: E402

buf = BytesIO()
Image.open(pack_png).convert("RGB").save(buf, "PNG")
detector = OpenVinoDetector(REPO / "evidence/ms02-l15c2d/detector", 2)
http = {}
hdr = lambda tok: {"Authorization": f"Bearer {tok}", "Content-Type": "image/png"}  # noqa: E731
with TestClient(create_app(Settings(model_dir=tmp), vision=vision, verifier=Verifier(), detector=detector), base_url="http://localhost") as api:
    http["no_token_status"] = api.post("/v1/products/screw/analyses", content=raw_png, headers={"Content-Type": "image/png"}).status_code
    http["invalid_token_status"] = api.post("/v1/products/screw/analyses", content=raw_png, headers=hdr("bad")).status_code
    http["read_only_token_status"] = api.post("/v1/products/screw/analyses", content=raw_png, headers=hdr("read")).status_code
    ok = api.post("/v1/products/screw/analyses", content=raw_png, headers=hdr("create"))
    body = ok.json()
    http["create_token"] = {"status": ok.status_code, "decision": body.get("decision"), "qualification": body.get("qualification"), "model_version": body.get("model_version"), "above_threshold": body.get("above_threshold")}
    for name, q in (("routing_screw_declared_screw", "?declared_product=screw"), ("routing_screw_undeclared", "")):
        r = api.post("/v1/routings" + q, content=buf.getvalue(), headers=hdr("create"))
        b = r.json()
        http[name] = {"status": r.status_code, "analysed": b.get("analysed"), "abstained": b.get("abstained"), "conformity_claimed": b.get("conformity_claimed"),
                      "items": [{k: i.get(k) for k in ("label", "reason", "outcome", "qualification", "model_decision")} for i in b.get("items", [])[:3]]}
after = {p.name: sha(p) for p in sorted(frozen_dir.glob("*")) if p.is_file()}
ms = sorted(x["inference_ms"] for x in rows)
summary = {"candidate": "E2a", "images": len(rows), "model_sha256": lock["model_sha256"], "threshold": lock["threshold"], "max_abs_score_diff_vs_experiment": max(diffs),
           "decisions": sorted({x["decision"] for x in rows}), "qualification": sorted({str(x["qualification"]) for x in rows}), "conforme_claimed": False,
           "frozen_models_unchanged": before == after and bool(before), "frozen_files_checked": len(before), "confirm_images_read": 0,
           "latency_ms": {"p50": ms[len(ms) // 2], "p95": ms[int(len(ms) * 0.95)]}, "http": http, "overlays": sorted(p.name for p in (OUT / "overlays").iterdir())}
(OUT / "e2a_ms02_check.json").write_text(json.dumps({"summary": summary, "rows": rows}, indent=1), encoding="utf-8")
print(json.dumps(summary))
