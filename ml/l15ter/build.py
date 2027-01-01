# ruff: noqa: E501
"""Build the L15ter datasets: validate events (Pandera), build the leak-free panels, split chronologically, write parquet + manifests (sha256) for DVC.

  python -m ml.l15ter.build real  --snapshot evidence/l15ter/snapshots/ms01.db --out datasets/ml/l15ter
  python -m ml.l15ter.build synthetic campaign-A control-0 stress-B --events-out datasets/synthetic/l15ter --out datasets/ml/l15ter

Real and synthetic outputs live in different trees and are never concatenated; nothing here trains a model."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

import pandas as pd

from . import features, real, schemas, simulator


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write_panel(name: str, events: pd.DataFrame, truth: pd.DataFrame | None, out: Path, extra: dict) -> dict:
    schemas.EVENTS.validate(events)
    if truth is not None:
        schemas.TRUTH.validate(truth)
    panel = features.build_panel(events, truth=truth)
    schemas.PANEL.validate(panel)
    split = features.chronological_split(panel)
    folder = out / name
    folder.mkdir(parents=True, exist_ok=True)
    panel.to_parquet(folder / "panel.parquet", index=False)
    pd.DataFrame({"product": panel["product"], "t": panel["t"], "split": split}).to_parquet(folder / "splits.parquet", index=False)
    eligible = panel[panel["eligible"]]
    by_split = {s: {"rows": int((split == s).sum()), "eligible": int(((split == s) & panel["eligible"]).sum()), "positives": int(((split == s) & panel["eligible"] & (panel["y_observable"] == 1)).sum())} for s in ("train", "validation", "test", "embargo")}
    manifest = {"dataset": name, "origin": str(panel["origin"].iloc[0]) if len(panel) else extra.get("origin"), "rows": len(panel), "eligible_rows": int(len(eligible)), "events": len(events),
                "prevalence_observable": float((eligible["y_observable"] == 1).mean()) if len(eligible) else None, "prevalence_oracle": float((panel["y_oracle"] == 1).sum() / max(panel["y_oracle"].notna().sum(), 1)) if truth is not None else None,
                "by_split": by_split, "horizon_h": features.HORIZON_H, "tau": features.TAU, "features": len(schemas.FEATURES), "excluded_products": sorted(features.EXCLUDED_PRODUCTS),
                "files": {"panel.parquet": _sha(folder / "panel.parquet"), "splits.parquet": _sha(folder / "splits.parquet")}, **extra}
    (folder / "manifest.json").write_text(json.dumps(manifest, indent=1), encoding="utf-8")
    return manifest


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("kind", choices=("real", "synthetic"))
    ap.add_argument("names", nargs="*")
    ap.add_argument("--snapshot", type=Path)
    ap.add_argument("--events-out", type=Path, default=Path("datasets/synthetic/l15ter"))
    ap.add_argument("--out", type=Path, default=Path("datasets/ml/l15ter"))
    a = ap.parse_args()
    results = {}
    if a.kind == "real":
        events = real.events_from_ms01(a.snapshot)
        results["real"] = write_panel("real", events, None, a.out, {"origin": "real", "provenance": real.PROVENANCE, "snapshot_sha256": _sha(a.snapshot)})
    else:
        for name in a.names:
            simulator.write(name, a.events_out)
            events = pd.read_parquet(a.events_out / name / "events.parquet")
            truth = pd.read_parquet(a.events_out / name / "truth.parquet")
            results[name] = write_panel(f"synthetic-{name}", events, truth, a.out, {"origin": "synthetic", "simulator": json.loads((a.events_out / name / "manifest.json").read_text())["simulator_version"]})
    print(json.dumps(results, indent=1, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
