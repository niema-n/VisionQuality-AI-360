# ruff: noqa: E501
"""L15C.3 T3 - why the frozen Screw PatchCore misses defects, from the SAVED L08 scores only (no model run, no image opened).

Everything below is descriptive and post hoc on an already-exposed test cohort: it can motivate experiments, it can NOT be
used to pick a threshold or a model (that needs defect examples outside the official test, see docs/l15c3-screw-remediation.md).
"""
import json
from pathlib import Path

import numpy as np
import pandas as pd


def auroc(pos, neg):
    pos, neg = np.asarray(pos), np.asarray(neg)
    if not len(pos) or not len(neg):
        return None
    ranks = pd.Series(np.concatenate([pos, neg])).rank().to_numpy()
    return float((ranks[: len(pos)].sum() - len(pos) * (len(pos) + 1) / 2) / (len(pos) * len(neg)))


def main() -> None:
    run = Path("evidence/ms04-l08/runs/screw")
    gold = next(Path("evidence/ms03-l06/gold/mvtec_ad-screw").iterdir())
    meta = pd.read_parquet(gold / "test-official.parquet")[["image_id", "defect_type", "defect_area_ratio"]]
    out = {}
    for model in ("patchcore", "padim", "knn"):
        path = run.parent / "screw" / model / "predictions.json" if model != "knn" else None
        if model == "knn":
            cand = [p for p in run.glob("*/predictions.json") if "baseline" in str(p) or "knn" in str(p)]
            path = cand[0] if cand else None
        if path is None or not path.exists():
            continue
        df = pd.DataFrame(json.loads(path.read_text(encoding="utf-8-sig")))[["image_id", "score", "alert", "label", "defect_type"]]
        df = df.merge(meta[["image_id", "defect_area_ratio"]], on="image_id")
        good = df[df.label == "normal"].score.to_numpy()
        rows = {}
        for dtype, g in df[df.label == "anomalous"].groupby("defect_type"):
            rows[dtype] = {"n": len(g), "recall_at_frozen_threshold": round(float(g.alert.mean()), 3), "auroc_vs_good": round(auroc(g.score, good), 3),
                           "median_score": round(float(g.score.median()), 3), "median_area_ratio": float(g.defect_area_ratio.median())}
        an = df[df.label == "anomalous"].copy()
        an["area_tertile"] = pd.qcut(an.defect_area_ratio, 3, labels=["small", "medium", "large"])
        tert = {str(k): {"n": len(g), "recall_at_frozen_threshold": round(float(g.alert.mean()), 3), "auroc_vs_good": round(auroc(g.score, good), 3), "median_area_ratio": float(g.defect_area_ratio.median())} for k, g in an.groupby("area_tertile", observed=True)}
        missed = an[~an.alert]
        alerted = an[an.alert]
        out[model] = {
            "n": len(df), "good_scores": {"median": round(float(np.median(good)), 3), "p95": round(float(np.quantile(good, 0.95)), 3), "max": round(float(good.max()), 3)},
            "alerting_score_min": round(float(alerted.score.min()), 3) if len(alerted) else None, "missed_score_max": round(float(missed.score.max()), 3),
            "by_defect_type": rows, "by_defect_area_tertile": tert,
            "missed_scores_above_good_median": int((missed.score > np.median(good)).sum()), "missed_total": len(missed),
            "missed_scores_above_good_p95": int((missed.score > np.quantile(good, 0.95)).sum()),
            "spearman_area_vs_score_anomalous": round(float(an.defect_area_ratio.corr(an.score, method="spearman")), 3),
        }
    Path("evidence/l15c3/screw_diagnosis.json").write_text(json.dumps(out, indent=1), encoding="utf-8")
    print(json.dumps(out, indent=1))


if __name__ == "__main__":
    main()
