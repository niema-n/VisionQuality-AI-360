# ruff: noqa: E501
"""L15ter.C T2 - verification of the design on the SYNTHETIC campaign before any model: windows, embargo, review bias, observable target versus latent truth.
Runs in the training image (offline, read-only mounts). No model, no test metric: only properties of the data and of the target."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, "/repo")
from ml.l15ter import features, schemas  # noqa: E402

DATA = Path("/data")  # datasets/ml/l15ter (read-only)
SYN = Path("/synthetic")  # datasets/synthetic/l15ter (read-only)
name = "campaign-A"
panel = pd.read_parquet(DATA / f"synthetic-{name}" / "panel.parquet")
splits = pd.read_parquet(DATA / f"synthetic-{name}" / "splits.parquet")
events = pd.read_parquet(SYN / name / "events.parquet")
truth = pd.read_parquet(SYN / name / "truth.parquet")
panel = panel.assign(split=splits["split"].to_numpy())
out: dict = {"dataset": name, "origin": "synthetic"}

# 1) embargo and chronology between the blocks
blocks = {s: panel.loc[panel["split"] == s, "t"] for s in ("train", "validation", "test")}
out["blocks"] = {s: {"first": str(b.min()), "last": str(b.max()), "rows": int(len(b))} for s, b in blocks.items()}
out["gaps_days"] = {"train_to_validation": (blocks["validation"].min() - blocks["train"].max()) / pd.Timedelta(days=1), "validation_to_test": (blocks["test"].min() - blocks["validation"].max()) / pd.Timedelta(days=1)}
horizon_plus_lag = (features.HORIZON_H + features.REVIEW_LAG_MAX_H) / 24
out["embargo_ok"] = bool(min(out["gaps_days"].values()) >= horizon_plus_lag)  # 4 days >= 24 h + 72 h
# no target window of an earlier block may reach into a later block: the last train row's window (t, t+H] and its label maturity t+H+lag end before the validation starts
out["train_label_horizon_ends_before_validation"] = bool(blocks["train"].max() + pd.Timedelta(hours=features.HORIZON_H + features.REVIEW_LAG_MAX_H) <= blocks["validation"].min())
out["validation_label_horizon_ends_before_test"] = bool(blocks["validation"].max() + pd.Timedelta(hours=features.HORIZON_H + features.REVIEW_LAG_MAX_H) <= blocks["test"].min())

# 2) windows: re-derive a sample of rows from the raw events with an independent, naive implementation and compare
rng = np.random.default_rng(0)
sample = panel[panel["eligible"]].sample(60, random_state=0)
mismatch = 0
ev = events.sort_values("created_at")
for _, r in sample.iterrows():
    e = ev[(ev["product"] == r["product"]) & (ev["created_at"] > r["t"] - pd.Timedelta(hours=24)) & (ev["created_at"] <= r["t"])]
    n_next = ((ev["product"] == r["product"]) & (ev["created_at"] > r["t"]) & (ev["created_at"] <= r["t"] + pd.Timedelta(hours=24))).sum()
    ok = len(e) == int(r["n_24h"]) and int(n_next) == int(r["n_next"]) and (np.isnan(r["flag_rate_24h"]) or abs(e["flagged"].mean() - r["flag_rate_24h"]) < 1e-9)
    mismatch += 0 if ok else 1
out["window_recomputation"] = {"rows_checked": 60, "mismatches": mismatch}

# 3) review bias: who gets reviewed, and what the observable target costs versus the latent truth
merged = events.merge(truth, on="event_id")
rev = merged[merged["verdict"].notna()]
qualified = merged[merged["qualification"] == "experimental_candidate"]
out["review"] = {"fraction_reviewed": float(merged["verdict"].notna().mean()), "reviewed_defect_rate": float((rev["verdict"] == "defect").mean()), "true_defect_rate_all": float(merged["latent_defect"].mean()),
                 "true_defect_rate_among_reviewed": float(rev["latent_defect"].mean()), "enrichment_factor": float(rev["latent_defect"].mean() / merged["latent_defect"].mean()),
                 "label_noise_observed": float((rev["verdict"].eq("defect") != rev["latent_defect"]).mean()), "median_delay_h": float(((rev["verdict_known_at"] - rev["created_at"]) / pd.Timedelta(hours=1)).median()),
                 "share_of_flagged_reviewed": float(qualified[qualified["flagged"]]["verdict"].notna().mean()), "share_of_unflagged_reviewed": float(qualified[~qualified["flagged"]]["verdict"].notna().mean())}
# 4) observable target versus latent truth on the rows where both exist
both = panel[panel["y_observable"].notna() & panel["y_oracle"].notna()]
a, b = both["y_observable"].astype(int), both["y_oracle"].astype(int)
out["observable_vs_oracle"] = {"rows": int(len(both)), "agreement": float((a == b).mean()), "prevalence_observable": float(a.mean()), "prevalence_oracle": float(b.mean()),
                               "observable_recovers_oracle_positives": float(((a == 1) & (b == 1)).sum() / max(b.sum(), 1)), "observable_false_positive_rate_vs_oracle": float(((a == 1) & (b == 0)).sum() / max((b == 0).sum(), 1)),
                               "rows_without_observable_target": int((~panel["eligible"]).sum()), "share_without_observable_target": float((~panel["eligible"]).mean())}
# 5) the target never uses model flags / alerts: the only inputs of y_observable are verdicts and counts (structural check on the code)
src = Path("/repo/ml/l15ter/features.py").read_text(encoding="utf-8")
body = src[src.index("# ---- target"): src.index("panel = pd.DataFrame(rows)")]
out["target_uses_flags_or_scores"] = any(tok in body for tok in ("flagged[", "margin[", "raw_score"))
# 6) group sizes and leakage gate on the stored panel: no feature name looks like a target
out["feature_names_safe"] = not any(c.startswith(("y_", "next_", "n_next")) for c in schemas.FEATURES)
out["pass"] = bool(out["embargo_ok"] and out["train_label_horizon_ends_before_validation"] and out["validation_label_horizon_ends_before_test"] and mismatch == 0 and not out["target_uses_flags_or_scores"] and out["feature_names_safe"])
Path("/out").mkdir(exist_ok=True)
Path("/out/design_checks.json").write_text(json.dumps(out, indent=1, default=str), encoding="utf-8")
print(json.dumps(out, indent=1, default=str))
sys.exit(0 if out["pass"] else 1)
