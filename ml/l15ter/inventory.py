# ruff: noqa: E501
"""L15ter T1/T2: inventory of the data usable for predictive ML in MS01, MS03, MS04 and MS05, quantified by nature (real / simulated / synthetic / human labels), and the
feasibility verdict against the pre-registered criteria. Reads READ-ONLY snapshots (sqlite copies) and the real panel manifest; it audits nothing else.

  python -m ml.l15ter.inventory --snapshots evidence/l15ter/snapshots --real-manifest datasets/ml/l15ter/real/manifest.json --out docs/refactoring/l15ter/inventory.json"""
from __future__ import annotations

import argparse
import json
import sqlite3
from pathlib import Path

PROTOCOL = Path(__file__).with_name("protocol.json")


def _db(path: Path) -> sqlite3.Connection:
    db = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)
    db.row_factory = sqlite3.Row
    return db


def _q(db, sql, *args):
    return [dict(r) for r in db.execute(sql, args)]


def ms01(snap: Path) -> dict:
    db = _db(snap / "ms01.db")
    insp = _q(db, "SELECT source,product,COUNT(*) n,MIN(created_at) first,MAX(created_at) last FROM inspections GROUP BY 1,2")
    days = _q(db, "SELECT substr(created_at,1,10) d,COUNT(*) n FROM inspections GROUP BY 1 ORDER BY 1")
    decisions = _q(db, "SELECT json_extract(result,'$.decision') decision,json_extract(result,'$.qualification') qualification,COUNT(*) n FROM inspections GROUP BY 1,2")
    reviews = _q(db, "SELECT COUNT(*) n FROM reviews")[0]["n"]
    verdicts = _q(db, "SELECT verdict,COUNT(*) n FROM inspections GROUP BY 1")
    video = _q(db, "SELECT origin,source_declared,COUNT(*) sessions,SUM(frames_processed) frames,SUM(unique_tracks) tracks,MIN(started_at) first,MAX(started_at) last FROM video_sessions GROUP BY 1,2")
    events = _q(db, "SELECT origin,type,COUNT(*) n FROM video_events GROUP BY 1,2")
    return {"inspections": {"total": sum(r["n"] for r in insp), "by_source_product": insp, "distinct_days": len(days), "per_day": days, "largest_day_share": max(d["n"] for d in days) / sum(d["n"] for d in days), "decisions": decisions,
                            "nature": "real images from public lab datasets (MVTec AD) played through the portal and QA scripts: NOT a production line"},
            "human_labels": {"reviews": reviews, "verdicts": verdicts}, "video_sessions": video, "video_events": events,
            "video_nature": "every video session of the platform comes from the simulation pack or QA scripts; sessions declared webcam/video_file are `physical_unverified` labels, not physical captures",
            "images": _q(db, "SELECT COUNT(*) n FROM images")[0]["n"]}


def ms05(snap: Path) -> dict:
    db = _db(snap / "ms05.db")
    return {"records_mirror_of_ms01": _q(db, "SELECT COUNT(*) n FROM records")[0]["n"], "reports": _q(db, "SELECT kind,status,COUNT(*) n FROM reports GROUP BY 1,2"), "alerts": _q(db, "SELECT kind,status,COUNT(*) n FROM alerts GROUP BY 1,2"),
            "runs": _q(db, "SELECT status,COUNT(*) n,MIN(created_at) first,MAX(created_at) last FROM runs GROUP BY 1"), "video_events": _q(db, "SELECT origin,COUNT(*) n FROM video_events GROUP BY 1"),
            "usability": "derived from MS01 (records are a copy; KPIs, drift and alerts are computed from the same scores): useful as monitoring context, CIRCULAR as a prediction target; reports are not independent data"}


def ms04(snap: Path) -> dict:
    db = _db(snap / "ms04_mlflow.db")
    return {"experiments": _q(db, "SELECT e.name,COUNT(r.run_uuid) runs FROM experiments e LEFT JOIN runs r ON r.experiment_id=e.experiment_id GROUP BY e.name"), "registered_models": _q(db, "SELECT COUNT(*) n FROM registered_models")[0]["n"],
            "model_versions": _q(db, "SELECT COUNT(*) n FROM model_versions")[0]["n"], "metrics_rows": _q(db, "SELECT COUNT(*) n FROM metrics")[0]["n"],
            "usability": "training/benchmark metadata of the anomaly models (one row per experiment run): not a time series of production quality"}


def ms03(snap: Path) -> dict:
    path = snap / "ms03_catalogue.json"
    if not path.exists():
        return {"note": "catalogue snapshot absent"}
    data = json.loads(path.read_text(encoding="utf-8"))
    return {"datasets": [{k: d[k] for k in ("dataset_id", "product_category", "license")} for d in data["datasets"]["body"]["datasets"]], "published_catalogue_versions": len(data["catalogue"]["body"]),
            "usability": "image datasets (MVTec AD train/validation/test, Gold manifests): the substrate of the anomaly models, not a production-time series; the published catalogue is empty"}


def feasibility(m01: dict, real_manifest: dict) -> dict:
    crit = json.loads(PROTOCOL.read_text(encoding="utf-8"))["feasibility_real_data"]["criteria"]
    qualified = {r["product"] for r in m01["inspections"]["by_source_product"] if any(d["qualification"] == "experimental_candidate" for d in m01["inspections"]["decisions"])} - {"screw"}
    decided = sum(r["n"] for r in m01["human_labels"]["verdicts"] if r["verdict"] in ("normal", "defect"))
    positives = {s: v["positives"] for s, v in real_manifest["by_split"].items() if s in ("train", "validation", "test")}
    measured = {"min_real_inspections": m01["inspections"]["total"], "min_distinct_days": m01["inspections"]["distinct_days"], "min_human_verdicts": decided, "min_eligible_panel_rows": real_manifest["eligible_rows"],
                "min_positive_rows_per_split": min(positives.values()) if positives else 0, "min_products_with_qualified_model": len(qualified), "min_production_provenance_share": 0.0}
    rows = {k: {"required": v, "measured": measured[k], "met": measured[k] >= v} for k, v in crit.items()}
    return {"criteria": rows, "all_met": all(r["met"] for r in rows.values()), "verdict": "GO" if all(r["met"] for r in rows.values()) else "NO-GO for real-data modelling: use the synthetic path only (flagged synthetic)"}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--snapshots", type=Path, required=True)
    ap.add_argument("--real-manifest", type=Path, required=True)
    ap.add_argument("--synthetic-manifests", type=Path, nargs="*", default=[])
    ap.add_argument("--out", type=Path, required=True)
    a = ap.parse_args()
    m01 = ms01(a.snapshots)
    real_manifest = json.loads(a.real_manifest.read_text(encoding="utf-8"))
    synthetic = {json.loads(p.read_text(encoding="utf-8"))["dataset"]: json.loads(p.read_text(encoding="utf-8")) for p in a.synthetic_manifests}
    report = {"sources": {"ms01": m01, "ms03": ms03(a.snapshots), "ms04": ms04(a.snapshots), "ms05": ms05(a.snapshots)},
              "by_nature": {"real_lab_inspections": m01["inspections"]["total"], "simulation_video_sessions": sum(v["sessions"] for v in m01["video_sessions"] if v["origin"] == "simulation"),
                            "declared_physical_unverified_video_sessions": sum(v["sessions"] for v in m01["video_sessions"] if v["origin"] == "physical_unverified"), "physical_verified": 0,
                            "synthetic_datasets": {n: {"events": m["events"], "rows": m["rows"], "eligible": m["eligible_rows"], "prevalence_observable": m["prevalence_observable"]} for n, m in synthetic.items()},
                            "human_labels": {"verdicts_real": sum(r["n"] for r in m01["human_labels"]["verdicts"] if r["verdict"] in ("normal", "defect")), "reviews_real": m01["human_labels"]["reviews"]}},
              "real_panel": {k: real_manifest[k] for k in ("rows", "eligible_rows", "by_split", "provenance")}, "feasibility_real_data": feasibility(m01, real_manifest)}
    a.out.parent.mkdir(parents=True, exist_ok=True)
    a.out.write_text(json.dumps(report, indent=1, default=str), encoding="utf-8")
    print(json.dumps({"by_nature": report["by_nature"], "feasibility": report["feasibility_real_data"]["verdict"], "criteria": {k: (v["measured"], v["required"], v["met"]) for k, v in report["feasibility_real_data"]["criteria"].items()}}, indent=1, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
