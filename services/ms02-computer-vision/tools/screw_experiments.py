# ruff: noqa: E501
"""L15C.3B - one pre-registered Screw PatchCore experiment (E1..E5) in the offline benchmark container.

  docker run --rm --network none --cpus 4 -m 7g -v <repo>:/repo:ro -v <out>:/out --entrypoint python vq360-ms02:net8 \
      /repo/services/ms02-computer-vision/tools/screw_experiments.py --experiment E1 --out /out/E1

Protocol: experiments/l15c3/screw_remediation.json (pre-registered, sha256 in the ledger). Fit on the 256 Gold train normals only (plus
rotations for E1), calibrate on the 64 Gold validation normals, score the 82 DEV test images. CONFIRM images are unreadable here
(`Access` refuses them) unless `--phase confirm` is given a lock written by the runner after selection; that phase reads each confirm
image once, with the threshold frozen in the lock. Test images never enter training, augmentation or calibration.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import random
import statistics
import sys
from pathlib import Path
from time import perf_counter

import numpy as np
import pandas as pd

SEED = 42


# ---------------------------------------------------------------- pure helpers (unit-tested, no torch)
class LeakError(RuntimeError):
    pass


class Access:
    """Gatekeeper for test images: only the ids of the current phase may be read, and every read is logged."""

    def __init__(self, allowed: set[str], forbidden: set[str]) -> None:
        if allowed & forbidden:
            raise LeakError("allowed and forbidden test ids overlap")
        self.allowed, self.forbidden, self.read_ids = set(allowed), set(forbidden), []

    def check(self, image_id: str) -> None:
        if image_id in self.forbidden or image_id not in self.allowed:
            raise LeakError(f"test image {image_id} may not be read in this phase")
        self.read_ids.append(image_id)


def wilson(k: int, n: int, z: float = 1.96) -> tuple[float, float]:
    if n == 0:
        return (0.0, 1.0)
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return (max(0.0, c - h), min(1.0, c + h))


def auroc(pos, neg):
    pos, neg = np.asarray(pos, float), np.asarray(neg, float)
    if not len(pos) or not len(neg):
        return None
    ranks = pd.Series(np.concatenate([pos, neg])).rank().to_numpy()
    return float((ranks[: len(pos)].sum() - len(pos) * (len(pos) + 1) / 2) / (len(pos) * len(neg)))


def thresholds(val_scores, dev_normal_scores) -> dict[str, float]:
    """The three pre-registered policies. Only normal images are used; no defect label or score enters a threshold."""
    v = np.asarray(val_scores, float)
    both = np.concatenate([v, np.asarray(dev_normal_scores, float)])
    return {"val_q95": float(np.quantile(v, 0.95, method="higher")), "val_q99": float(np.quantile(v, 0.99, method="higher")),
            "norm_q90": float(np.quantile(both, 0.90, method="higher"))}


def operating_point(scores: dict[str, float], meta: pd.DataFrame, threshold: float) -> dict:
    df = meta.assign(score=meta.image_id.map(scores))
    an, no = df[df.label == "anomalous"], df[df.label == "normal"]
    tp, fn = int((an.score > threshold).sum()), int((an.score <= threshold).sum())
    fp, tn = int((no.score > threshold).sum()), int((no.score <= threshold).sum())
    lo, hi = wilson(tp, tp + fn)
    flo, fhi = wilson(fp, fp + tn)
    return {"threshold": threshold, "tp": tp, "fn": fn, "fp": fp, "tn": tn, "recall": tp / (tp + fn), "recall_wilson95": [round(lo, 3), round(hi, 3)],
            "fpr": fp / (fp + tn) if fp + tn else None, "fpr_wilson95": [round(flo, 3), round(fhi, 3)]}


def breakdown(scores: dict[str, float], meta: pd.DataFrame, threshold: float) -> dict:
    df = meta.assign(score=meta.image_id.map(scores))
    good = df[df.label == "normal"].score.to_numpy()
    an = df[df.label == "anomalous"].copy()
    by_type = {t: {"n": len(g), "recall": round(float((g.score > threshold).mean()), 3), "auroc_vs_good": round(auroc(g.score, good), 3), "median_score": round(float(g.score.median()), 4)} for t, g in an.groupby("defect_type")}
    an["area_tertile"] = pd.qcut(an.defect_area_ratio, 3, labels=["small", "medium", "large"])
    by_area = {str(k): {"n": len(g), "recall": round(float((g.score > threshold).mean()), 3), "auroc_vs_good": round(auroc(g.score, good), 3), "median_area_ratio": float(g.defect_area_ratio.median())} for k, g in an.groupby("area_tertile", observed=True)}
    return {"by_defect_type": by_type, "by_area_tertile": by_area}


def metrics_for(scores: dict[str, float], meta: pd.DataFrame, policies: dict[str, float]) -> dict:
    df = meta.assign(score=meta.image_id.map(scores))
    return {"auroc": auroc(df[df.label == "anomalous"].score, df[df.label == "normal"].score), "policies": {n: operating_point(scores, meta, t) for n, t in policies.items()},
            **breakdown(scores, meta, policies["val_q95"])}


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


# ---------------------------------------------------------------- experiment
def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--experiment", required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--repo", type=Path, default=Path("/repo"))
    ap.add_argument("--phase", choices=("dev", "confirm"), default="dev")
    ap.add_argument("--lock", type=Path)
    ap.add_argument("--limit", type=int, default=0, help="smoke test: N train/validation images and N dev images per defect type; the result is flagged smoke")
    ap.add_argument("--params-json", type=Path, help="parameters of a composed experiment (E5), written by the runner from the rule")
    a = ap.parse_args()
    repo, out = a.repo, a.out
    out.mkdir(parents=True, exist_ok=True)
    plan = json.loads((repo / "experiments/l15c3/screw_remediation.json").read_text(encoding="utf-8"))
    split = json.loads((repo / "experiments/l15c3/screw_dev_confirm_split.json").read_text(encoding="utf-8"))
    dev_ids, confirm_ids = set(split["dev"]), set(split["confirm"])
    if a.params_json:
        params = json.loads(a.params_json.read_text(encoding="utf-8"))
    else:
        params = next(e["parameters"] for e in plan["experiments"] if e["id"] == a.experiment)
    gold = next((repo / "evidence/ms03-l06/gold/mvtec_ad-screw").iterdir())
    train = pd.read_parquet(gold / "train.parquet")
    val = pd.read_parquet(gold / "validation.parquet")
    test = pd.read_parquet(gold / "test-official.parquet")
    assert (train.scientific_split == "train").all() and (val.scientific_split == "validation").all() and (train.label == "normal").all() and (val.label == "normal").all()
    assert not set(train.image_id) & set(test.image_id) and not set(val.image_id) & set(test.image_id)
    if a.limit:
        train, val = train.head(a.limit), val.head(a.limit)
    root = repo / "datasets/screw"
    access = Access(dev_ids if a.phase == "dev" else confirm_ids, confirm_ids if a.phase == "dev" else dev_ids)

    sys.path[:0] = [str(repo / "services/ms02-computer-vision/benchmark")]
    import resource  # noqa: PLC0415 - Unix only: this module is also imported on the Windows host for its pure helpers

    import torch  # noqa: PLC0415
    from models import DeepCandidate, rgb_pixels  # noqa: PLC0415

    random.seed(SEED)
    np.random.seed(SEED)
    torch.manual_seed(SEED)
    torch.set_num_threads(4)
    torch.set_num_interop_threads(1)
    torch.use_deterministic_algorithms(True)
    size = int(params["size"])
    weights = (repo / "evidence/ms04-l07/weights/resnet18-f37072fd.pth") if params["backbone"] == "resnet18" else (repo / "evidence/ms02-l15c3b/weights" / params["weights"])
    prov = json.loads((repo / "evidence/ms02-l15c3b/weights/wide_resnet50_2.provenance.json").read_text()) if params["backbone"] != "resnet18" else None
    weights_sha = sha256_file(weights)
    if params["backbone"] == "resnet18":
        assert weights_sha == "f37072fd47e89c5e827621c5baffa7500819f7896bbacec160b1a16c560e07ec"
    else:
        assert weights_sha == prov["sha256"] and weights_sha.startswith("95faca4d")

    def pixels(path: Path, row) -> np.ndarray:
        raw = path.read_bytes()
        if hashlib.sha256(raw).hexdigest() != row.image_sha256:
            raise ValueError(f"{path} differs from the Gold manifest")
        return rgb_pixels(raw, size, row.pixel_mode, int(row.width), int(row.height))

    settings = {k: params[k] for k in ("backbone", "layers", "coreset_sampling_ratio", "neighbors")}
    model = DeepCandidate("patchcore", settings, Path("/tmp/l15c3b-engine"))
    result = {"smoke": bool(a.limit), "experiment": a.experiment, "phase": a.phase, "parameters": params, "weights_sha256": weights_sha, "seed": SEED}
    if a.phase == "dev":
        started = perf_counter()
        images = [pixels(root / r.relative_image_path, r) for r in train.itertuples()]
        if params.get("augment") == "rot4":  # rotations only: a mirrored thread would have the wrong handedness
            images = [np.ascontiguousarray(np.rot90(img, k)) for img in images for k in range(4)]
        result["train_images_fitted"] = len(images)
        result["load_seconds"] = round(perf_counter() - started, 2)
        started = perf_counter()
        model.fit(images, weights, 8)
        result["fit_seconds"] = round(perf_counter() - started, 2)
        del images
        model.save(out / "model.pt")
        result["model_sha256"], result["model_bytes"] = sha256_file(out / "model.pt"), (out / "model.pt").stat().st_size
    else:
        lock = json.loads(a.lock.read_text(encoding="utf-8"))
        if lock["candidate"] != a.experiment or lock["model_sha256"] != sha256_file(out / "model.pt"):
            raise LeakError("lock does not match the candidate model")
        model.load(out / "model.pt")
        result["model_sha256"] = lock["model_sha256"]

    def score_rows(frame: pd.DataFrame, reader):
        scores, timings = {}, []
        for r in frame.itertuples():
            px = reader(r)
            started = perf_counter()
            scores[r.image_id] = float(model.predict(px).pred_score.reshape(-1)[0])
            timings.append(perf_counter() - started)
        return scores, timings

    if a.phase == "dev":
        for r in val.head(5).itertuples():  # warm-up (not recorded)
            model.predict(pixels(root / r.relative_image_path, r))
        val_scores, _ = score_rows(val, lambda r: pixels(root / r.relative_image_path, r))

        def read_test(r):
            access.check(r.image_id)
            return pixels(root / r.relative_image_path, r)

        dev = test[test.image_id.isin(dev_ids)].sort_values("image_id")
        if a.limit:
            dev = dev.groupby("defect_type").head(max(2, a.limit // 4))
        dev_scores, timings = score_rows(dev, read_test)
        pol = thresholds(list(val_scores.values()), [dev_scores[i] for i in dev[dev.label == "normal"].image_id])
        result |= {"validation_scores": val_scores, "dev_scores": dev_scores, "policies": pol, "dev_metrics": metrics_for(dev_scores, dev[["image_id", "label", "defect_type", "defect_area_ratio"]], pol),
                   "validation_false_alerts_val_q95": int(sum(v > pol["val_q95"] for v in val_scores.values())),
                   "latency_ms": {"p50": round(statistics.median(timings) * 1000, 1), "p95": round(float(np.quantile(timings, 0.95)) * 1000, 1)}}
    else:
        conf = test[test.image_id.isin(confirm_ids)].sort_values("image_id")

        def read_confirm(r):
            access.check(r.image_id)
            return pixels(root / r.relative_image_path, r)

        conf_scores, timings = score_rows(conf, read_confirm)
        pol = {"val_q95": lock["threshold"]}
        result |= {"confirm_scores": conf_scores, "policies": pol, "confirm_metrics": metrics_for(conf_scores, conf[["image_id", "label", "defect_type", "defect_area_ratio"]], {"val_q95": lock["threshold"], "val_q99": lock["val_q99"], "norm_q90": lock["norm_q90"]}),
                   "latency_ms": {"p50": round(statistics.median(timings) * 1000, 1), "p95": round(float(np.quantile(timings, 0.95)) * 1000, 1)}}
    result["test_images_read"] = len(access.read_ids)
    result["test_ids_read_sha256"] = hashlib.sha256("\n".join(sorted(access.read_ids)).encode()).hexdigest()
    result["confirm_ids_read"] = len(set(access.read_ids) & confirm_ids)
    result["peak_rss_mib"] = round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024, 1)
    (out / ("result.json" if a.phase == "dev" else "confirm_result.json")).write_text(json.dumps(result, indent=1), encoding="utf-8")
    print(json.dumps({k: result[k] for k in result if k in ("experiment", "phase", "fit_seconds", "peak_rss_mib", "latency_ms", "confirm_ids_read", "test_images_read")}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
