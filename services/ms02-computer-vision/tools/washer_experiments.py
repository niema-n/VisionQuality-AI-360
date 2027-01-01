# ruff: noqa: E501
"""L15C.3D - container runner of ONE Washer anomaly candidate (offline, repo read-only): `fit` then, after a lock, `test`.

`fit` reads TRAIN and VALIDATION normals only (the test parquet is never opened), calibrates val_q95/val_q99 on validation normals, computes the
validation-only operational gates and saves the model. `test` verifies the lock (candidate, model SHA-256, thresholds frozen before any test access)
and scores the held-out official test ONCE per candidate with those thresholds - no recalibration.
Images are JPEG (512x512): they are decoded to RGB and resized to the candidate size (the MVTec PNG loader would refuse them).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import random
import statistics
import sys
from pathlib import Path
from time import perf_counter

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).parent))
import screw_experiments as se  # noqa: E402  (pure helpers: wilson, auroc, operating_point)

SEED = 42
GOLD = "evidence/l15c3c/registry/edge_impulse_flat_washers/gold/edge_impulse_flat_washers_497653"
RESNET18_SHA = "f37072fd47e89c5e827621c5baffa7500819f7896bbacec160b1a16c560e07ec"


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def policies_from(validation_scores: list[float]) -> dict[str, float]:
    v = np.asarray(validation_scores, float)
    return {"val_q95": float(np.quantile(v, 0.95, method="higher")), "val_q99": float(np.quantile(v, 0.99, method="higher"))}


def split_half_stability(scores: dict[str, float], q: float = 0.95) -> dict:
    """Validation-only gate: threshold from one half of the validation normals, false-alert rate on the other half (and swapped)."""
    ids = sorted(scores)
    a, b = ids[0::2], ids[1::2]
    rates = []
    for fit_ids, eval_ids in ((a, b), (b, a)):
        t = float(np.quantile([scores[i] for i in fit_ids], q, method="higher"))
        rates.append(sum(scores[i] > t for i in eval_ids) / len(eval_ids))
    return {"false_alert_rate_ab": rates[0], "false_alert_rate_ba": rates[1], "max": max(rates)}


def background_breakdown(scores: dict[str, float], meta: pd.DataFrame, threshold: float) -> dict:
    out = {}
    for bg, g in meta.groupby("background"):
        sub = g.assign(defect_type=g.label, defect_area_ratio=0.0)
        out[bg] = {"n": len(g), "n_anomalous": int((g.label == "anomalous").sum()), "auroc": se.auroc(sub[sub.label == "anomalous"].image_id.map(scores), sub[sub.label == "normal"].image_id.map(scores)),
                   "recall": float((sub[sub.label == "anomalous"].image_id.map(scores) > threshold).mean())}
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--candidate", required=True)
    ap.add_argument("--phase", choices=("fit", "test"), default="fit")
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--repo", type=Path, default=Path("/repo"))
    ap.add_argument("--lock", type=Path)
    ap.add_argument("--limit", type=int, default=0, help="light benchmark: N train / N//2 validation images; result flagged benchmark")
    a = ap.parse_args()
    repo, out = a.repo, a.out
    out.mkdir(parents=True, exist_ok=True)
    plan = json.loads((repo / "experiments/l15c3d/washer_comparison.json").read_text(encoding="utf-8"))
    cand = next(c for c in plan["candidates"] if c["id"] == a.candidate)
    params = cand["parameters"]
    gold = repo / GOLD
    for name, digest in plan["data"]["gold_parquet_sha256"].items():
        if (gold / name).exists() and sha(gold / name) != digest:
            raise ValueError(f"{name} differs from the pre-registered partition")
    sys.path[:0] = [str(repo / "services/ms02-computer-vision/benchmark")]
    import resource  # noqa: PLC0415 - Unix only

    import torch  # noqa: PLC0415
    from models import Baseline, DeepCandidate  # noqa: PLC0415
    from PIL import Image  # noqa: PLC0415

    random.seed(SEED)
    np.random.seed(SEED)
    torch.manual_seed(SEED)
    torch.set_num_threads(4)
    torch.set_num_interop_threads(1)
    torch.use_deterministic_algorithms(True)
    size = int(params["size"])
    deep = params["family"] != "knn_baseline"
    weights = repo / "evidence/ms04-l07/weights/resnet18-f37072fd.pth"
    if deep:
        assert sha(weights) == RESNET18_SHA
    settings = {k: v for k, v in params.items() if k not in ("family", "size")}
    if deep:
        model = DeepCandidate(params["family"], settings, Path("/tmp/l15c3d-engine"))
    else:
        model = Baseline(settings)

    def pixels(row) -> np.ndarray:
        path = repo / "datasets" / row.relative_image_path
        raw = path.read_bytes()
        if hashlib.sha256(raw).hexdigest() != row.image_sha256:
            raise ValueError(f"{path} differs from the Gold manifest")
        import io  # noqa: PLC0415

        with Image.open(io.BytesIO(raw)) as im:
            return np.array(im.convert("RGB").resize((size, size), Image.Resampling.BILINEAR))

    def score(px: np.ndarray) -> float:
        return float(model.predict(px).pred_score.reshape(-1)[0]) if deep else model.score(px)

    result = {"candidate": a.candidate, "phase": a.phase, "benchmark": bool(a.limit), "parameters": params, "seed": SEED, "weights_sha256": sha(weights) if deep else None}
    if a.phase == "fit":
        train, val = pd.read_parquet(gold / "train.parquet"), pd.read_parquet(gold / "validation.parquet")
        assert (train.scientific_split == "train").all() and (val.scientific_split == "validation").all() and (train.label == "normal").all() and (val.label == "normal").all()
        assert not set(train.duplicate_group) & set(val.duplicate_group)
        if a.limit:
            train, val = train.head(a.limit), val.head(max(4, a.limit // 2))
        started = perf_counter()
        images = [pixels(r) for r in train.itertuples()]
        result["load_seconds"] = round(perf_counter() - started, 2)
        started = perf_counter()
        model.fit(images, weights, 8) if deep else model.fit(images)
        result["fit_seconds"] = round(perf_counter() - started, 2)
        result["train_images_fitted"] = len(images)
        del images
        model_path = out / "model.bin"
        model.save(model_path)
        result["model_sha256"], result["model_bytes"] = sha(model_path), model_path.stat().st_size
        vrows = list(val.itertuples())
        for r in vrows[:3]:  # warm-up, not recorded
            score(pixels(r))
        scores, timings = {}, []
        for r in vrows:
            px = pixels(r)
            t0 = perf_counter()
            scores[r.image_id] = score(px)
            timings.append(perf_counter() - t0)
        pol = policies_from(list(scores.values()))
        stab = split_half_stability(scores)
        result |= {"validation_scores": scores, "policies": pol, "validation_false_alerts_val_q95": int(sum(v > pol["val_q95"] for v in scores.values())), "split_half": stab,
                   "latency_ms": {"p50": round(statistics.median(timings) * 1000, 1), "p95": round(float(np.quantile(timings, 0.95)) * 1000, 1)}, "test_images_read": 0}
    else:
        lock = json.loads(a.lock.read_text(encoding="utf-8"))
        entry = lock["candidates"][a.candidate]
        model_path = out / "model.bin"
        if sha(model_path) != entry["model_sha256"]:
            raise se.LeakError("the model differs from the locked one")
        model.load(model_path)
        test = pd.read_parquet(gold / "test-official.parquet").sort_values("image_id")
        assert (test.scientific_split == "test").all() and (test.source_category == "testing").all()
        scores, timings = {}, []
        for r in test.itertuples():
            px = pixels(r)
            t0 = perf_counter()
            scores[r.image_id] = score(px)
            timings.append(perf_counter() - t0)
        meta = test[["image_id", "label", "background"]].assign(defect_type=lambda d: d.label, defect_area_ratio=0.0)
        pols = {"val_q95": entry["policies"]["val_q95"], "val_q99": entry["policies"]["val_q99"]}
        result |= {"test_scores": scores, "test_images_read": len(scores), "second_look": bool(entry.get("second_look")),
                   "test_metrics": {"auroc": se.auroc(meta[meta.label == "anomalous"].image_id.map(scores), meta[meta.label == "normal"].image_id.map(scores)),
                                    "policies": {n: se.operating_point(scores, meta, t) for n, t in pols.items()}, "by_background": background_breakdown(scores, test, pols["val_q95"])},
                   "latency_ms": {"p50": round(statistics.median(timings) * 1000, 1), "p95": round(float(np.quantile(timings, 0.95)) * 1000, 1)}, "model_sha256": entry["model_sha256"]}
    result["peak_rss_mib"] = round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024, 1)
    name = "result.json" if a.phase == "fit" else "test_result.json"
    (out / name).write_text(json.dumps(result, indent=1), encoding="utf-8")
    print(json.dumps({k: v for k, v in result.items() if k not in ("validation_scores", "test_scores")})[:1500])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
