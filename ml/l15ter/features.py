# ruff: noqa: E501
"""Leak-free temporal feature engineering: one row per (product, hour t), features from events known at or before t over TRAILING windows,
target from the events created strictly after t. Pandas + NumPy only (no scipy)."""
from __future__ import annotations

import numpy as np
import pandas as pd

from .schemas import FEATURES, WINDOWS

HORIZON_H = 24
TAU = 0.12  # target: human-confirmed (or latent, for the oracle) defect rate in the next window >= TAU
MIN_NEXT = 20  # at least this many inspections in the next window, else the row has no target
MIN_REVIEWED_NEXT = 15  # and at least this many human verdicts among them (observable target)
MIN_DEFECTS_NEXT = 3  # a positive needs at least this many confirmed defects (one lucky verdict is not a degradation)
REVIEW_LAG_MAX_H = 72  # a verdict arriving later than this is not waited for: the label is mature at t + H + lag
BASELINE_DAYS = 14
EXCLUDED_PRODUCTS = frozenset({"screw"})  # predictive_no_go: its flags carry no signal, no target is defined for it


def ks_statistic(a: np.ndarray, b: np.ndarray) -> float:
    """Two-sample Kolmogorov-Smirnov distance (no p-value): the largest gap between the two empirical CDFs."""
    if len(a) == 0 or len(b) == 0:
        return float("nan")
    grid = np.sort(np.concatenate([a, b]))
    return float(np.max(np.abs(np.searchsorted(np.sort(a), grid, side="right") / len(a) - np.searchsorted(np.sort(b), grid, side="right") / len(b))))


def _window(times: np.ndarray, t: np.datetime64, hours: float) -> slice:
    """Indices of events with created_at in (t - hours, t]: left-open, right-closed, so an event AT t is known but never one after t."""
    lo = np.searchsorted(times, t - np.timedelta64(int(hours * 3600), "s"), side="right")
    hi = np.searchsorted(times, t, side="right")
    return slice(lo, hi)


def build_panel(events: pd.DataFrame, *, truth: pd.DataFrame | None = None, horizon_h: int = HORIZON_H, tau: float = TAU, data_end: pd.Timestamp | None = None) -> pd.DataFrame:
    """Hourly panel per product. `data_end` defaults to the last event: labels not mature by then are left undefined (never imputed)."""
    events = events.sort_values("created_at").reset_index(drop=True)
    origin, scenario = events["origin"].iloc[0], events["scenario"].iloc[0]
    data_end = data_end or events["created_at"].max()
    oracle = None
    if truth is not None:
        oracle = events[["event_id"]].merge(truth, on="event_id", how="left")["latent_defect"].to_numpy(dtype=bool)
    rows = []
    for product, ev in events.groupby("product", sort=True):
        if product in EXCLUDED_PRODUCTS:
            continue
        idx = ev.index.to_numpy()
        ts = pd.to_datetime(ev["created_at"], utc=True).dt.tz_localize(None).to_numpy("datetime64[ns]")
        flagged, margin = ev["flagged"].to_numpy(float), ev["margin"].to_numpy(float)
        bright, contrast, ms = ev["brightness"].to_numpy(float), ev["contrast"].to_numpy(float), ev["inference_ms"].to_numpy(float)
        rgb = ev[["red", "green", "blue"]].to_numpy(float)
        verdict = ev["verdict"].astype(object).where(ev["verdict"].notna(), None).to_numpy(object)
        vtime = pd.to_datetime(ev["verdict_known_at"], utc=True).dt.tz_localize(None).to_numpy("datetime64[ns]")
        first, last = ts[0].astype("datetime64[h]"), ts[-1].astype("datetime64[h]")
        for t in np.arange(first + np.timedelta64(1, "h"), last + np.timedelta64(1, "h"), np.timedelta64(1, "h")).astype("datetime64[ns]"):
            row = {"origin": origin, "scenario": scenario, "product": product, "t": pd.Timestamp(t, tz="UTC")}
            for w in WINDOWS:
                s = _window(ts, t, w)
                n = s.stop - s.start
                row[f"n_{w}h"] = float(n)
                row[f"flag_rate_{w}h"] = float(flagged[s].mean()) if n else np.nan
                row[f"margin_mean_{w}h"] = float(margin[s].mean()) if n else np.nan
                row[f"margin_std_{w}h"] = float(margin[s].std()) if n > 1 else np.nan
            s24 = _window(ts, t, 24)
            n24 = s24.stop - s24.start
            base = _window(ts, t - np.timedelta64(24 * 3600, "s"), BASELINE_DAYS * 24)  # the 14 days BEFORE the current 24 h window
            row["margin_p90_24h"] = float(np.quantile(margin[s24], 0.9)) if n24 else np.nan
            for name, arr in (("brightness", bright), ("contrast", contrast)):
                row[f"{name}_mean_24h"] = float(arr[s24].mean()) if n24 else np.nan
                ref = arr[base]
                row[f"{name}_z_24h"] = float((arr[s24].mean() - ref.mean()) / (ref.std() + 1e-9)) if n24 and len(ref) > 5 else np.nan
            for k, name in enumerate(("red", "green", "blue")):
                row[f"{name}_mean_24h"] = float(rgb[s24, k].mean()) if n24 else np.nan
            row["ks_margin_24h_vs_14d"] = ks_statistic(margin[s24], margin[base]) if n24 and base.stop - base.start > 5 else np.nan
            row["inference_ms_p95_24h"] = float(np.quantile(ms[s24], 0.95)) if n24 else np.nan
            prev = _window(ts, t - np.timedelta64(24 * 3600, "s"), 24)
            row["flag_rate_change_24h"] = float(flagged[s24].mean() - flagged[prev].mean()) if n24 and prev.stop > prev.start else np.nan
            # human feedback: only verdicts KNOWN by t (verdict_known_at <= t), about inspections of the last 72 h
            s72 = _window(ts, t, 72)
            known = np.array([v is not None and vt <= t for v, vt in zip(verdict[s72], vtime[s72], strict=True)], dtype=bool)
            decided = known & np.array([v in ("normal", "defect") for v in verdict[s72]], dtype=bool)
            row["reviewed_n_72h"] = float(decided.sum())
            row["reviewed_defect_rate_72h"] = float(np.mean([v == "defect" for v in verdict[s72][decided]])) if decided.any() else np.nan
            unreviewed = ~known & (ts[s72] <= t)
            row["review_backlog_n"] = float(unreviewed.sum())
            row["review_backlog_oldest_h"] = float((t - ts[s72][unreviewed].min()) / np.timedelta64(1, "h")) if unreviewed.any() else 0.0
            hour = pd.Timestamp(t).hour
            dow = pd.Timestamp(t).day_of_week
            row.update(hour_sin=float(np.sin(2 * np.pi * hour / 24)), hour_cos=float(np.cos(2 * np.pi * hour / 24)), dow_sin=float(np.sin(2 * np.pi * dow / 7)), dow_cos=float(np.cos(2 * np.pi * dow / 7)))
            # ---- target: events created in (t, t + H], strictly after t
            lo, hi = np.searchsorted(ts, t, side="right"), np.searchsorted(ts, t + np.timedelta64(horizon_h * 3600, "s"), side="right")
            row["n_next"] = int(hi - lo)
            nxt_verdict, nxt_vtime = verdict[lo:hi], vtime[lo:hi]
            mature_at = t + np.timedelta64((horizon_h + REVIEW_LAG_MAX_H) * 3600, "s")
            reviewed = np.array([(v in ("normal", "defect")) and vt <= mature_at for v, vt in zip(nxt_verdict, nxt_vtime, strict=True)], dtype=bool)
            row["reviewed_next"] = int(reviewed.sum())
            mature = pd.Timestamp(mature_at, tz="UTC") <= data_end
            if mature and hi - lo >= MIN_NEXT and reviewed.sum() >= MIN_REVIEWED_NEXT:
                defects = int(np.sum([v == "defect" for v in nxt_verdict[reviewed]]))
                row["y_observable"] = int(defects >= MIN_DEFECTS_NEXT and defects / reviewed.sum() >= tau)
            else:
                row["y_observable"] = pd.NA
            if oracle is not None and hi - lo >= MIN_NEXT and pd.Timestamp(t, tz="UTC") + pd.Timedelta(hours=horizon_h) <= data_end:
                row["y_oracle"] = int(oracle[idx[lo:hi]].mean() >= tau)
            else:
                row["y_oracle"] = pd.NA
            rows.append(row)
    panel = pd.DataFrame(rows)
    panel["eligible"] = panel["y_observable"].notna()
    for c in ("y_observable", "y_oracle"):
        panel[c] = panel[c].astype("Int64")
    return panel[["origin", "scenario", "product", "t", *FEATURES, "n_next", "reviewed_next", "y_observable", "y_oracle", "eligible"]]


def chronological_split(panel: pd.DataFrame, *, train: float = 0.60, validation: float = 0.20, embargo_days: int = 4) -> pd.Series:
    """Label every row `train` / `validation` / `test` / `embargo` by TIME only (never by shuffling). A gap of `embargo_days` (>= horizon + label lag) separates the blocks
    so that no target window of an earlier block overlaps a later block."""
    t = panel["t"]
    start, end = t.min(), t.max()
    span = end - start
    cut1, cut2 = start + span * train, start + span * (train + validation)
    gap = pd.Timedelta(days=embargo_days)
    out = pd.Series("embargo", index=panel.index, dtype="object")
    out[t <= cut1 - gap] = "train"
    out[(t > cut1) & (t <= cut2 - gap)] = "validation"
    out[t > cut2] = "test"
    return out
