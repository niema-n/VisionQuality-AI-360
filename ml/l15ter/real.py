# ruff: noqa: E501
"""Real events from a READ-ONLY snapshot of the MS01 database (copy of workflow.db). Real here means real IMAGES analysed by the platform: they come from public lab
datasets (MVTec AD) played through the portal and QA scripts, NOT from a production line. Provenance says so on every row."""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import numpy as np
import pandas as pd

PROVENANCE = "ms01_lab_dataset_not_production"


def events_from_ms01(snapshot: Path) -> pd.DataFrame:
    db = sqlite3.connect(f"file:{Path(snapshot).as_posix()}?mode=ro", uri=True)
    db.row_factory = sqlite3.Row
    rows = db.execute("""SELECT i.id,i.product,i.created_at,i.result,i.revision,img.descriptor,
                                (SELECT payload FROM reviews r WHERE r.inspection_id=i.id AND r.revision=i.revision) AS payload,
                                (SELECT created_at FROM reviews r WHERE r.inspection_id=i.id AND r.revision=i.revision) AS reviewed_at
                         FROM inspections i JOIN images img ON img.sha256=i.sha256 ORDER BY i.created_at,i.id""").fetchall()
    out = []
    for r in rows:
        result = json.loads(r["result"])
        gray, mean = np.frombuffer(r["descriptor"][:64], dtype=np.uint8).astype(float), np.frombuffer(r["descriptor"][64:67], dtype=np.uint8).astype(float)
        threshold = float(result["image_threshold"])
        verdict = json.loads(r["payload"])["verdict"] if r["payload"] else None
        out.append({"event_id": r["id"], "origin": "real", "provenance": PROVENANCE, "scenario": "ms01-real", "product": r["product"], "created_at": r["created_at"], "known_at": r["created_at"],
                    "qualification": result["qualification"], "flagged": bool(result["above_threshold"]) and result["qualification"] == "experimental_candidate",
                    "margin": (float(result["raw_score"]) - threshold) / max(abs(threshold), 1e-6), "inference_ms": float(result["inference_ms"]), "brightness": float(gray.mean()),
                    "contrast": float(gray.std()), "red": float(mean[0]), "green": float(mean[1]), "blue": float(mean[2]), "verdict": verdict, "verdict_known_at": r["reviewed_at"] if verdict else None})
    events = pd.DataFrame(out)
    for col in ("created_at", "known_at", "verdict_known_at"):
        events[col] = pd.to_datetime(events[col], utc=True)
    return events
