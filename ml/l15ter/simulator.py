# ruff: noqa: E501
"""Reproducible TEMPORAL simulator of inspection events with degradation and drift scenarios. SYNTHETIC by construction: it writes under datasets/synthetic/, tags every
row `origin=synthetic` / `provenance=simulator:<version>`, keeps the latent truth in a SEPARATE file, and refuses to read any real data (there is no import of MS01 here)."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

import numpy as np
import pandas as pd

SCENARIOS = Path(__file__).with_name("scenarios.json")
QUALIFIED = {"bottle", "metal_nut"}  # screw is predictive_no_go: all its decisions are human_review_required, flags carry no information


def load_config(name: str) -> dict:
    raw = json.loads(SCENARIOS.read_text(encoding="utf-8"))
    cfg = json.loads(json.dumps(raw["common"]))
    spec = raw["datasets"][name]
    for key, value in spec.get("overrides", {}).items():
        cfg[key] = {**cfg[key], **value} if isinstance(value, dict) else value
    return {**cfg, "name": name, "version": raw["version"], "seed": spec["seed"], "days": spec["days"], "events": spec["events"]}


def _episode_effect(kind: str, day: np.ndarray, ev: dict, rng: np.random.Generator) -> tuple[np.ndarray, np.ndarray]:
    """(extra defect probability, acquisition drift in brightness SDs) per fractional day for one scenario event."""
    start, length, mag = ev["start_day"], ev["duration_days"], ev["magnitude"]
    if kind == "gradual_degradation":
        ramp = np.clip((day - start) / length, 0, 1) * ((day >= start) & (day < start + length + 4))  # rises linearly, stays 4 more days, then repaired
        return mag * ramp, np.zeros_like(day)
    if kind == "step_degradation":
        return mag * ((day >= start) & (day < start + length)), np.zeros_like(day)
    if kind == "nuisance_drift":  # acquisition/lighting change: raises false alarms, NOT the real defect rate
        return np.zeros_like(day), mag * ((day >= start) & (day < start + length))
    if kind == "intermittent":
        extra = np.zeros_like(day)
        for _ in range(ev.get("episodes", 3)):
            s = start + rng.uniform(0, max(length - 4, 1))
            extra += mag * ((day >= s) & (day < s + rng.uniform(1.5, 3.5)))
        return np.clip(extra, 0, mag), np.zeros_like(day)
    raise ValueError(f"unknown scenario event {kind}")


def simulate(name: str) -> tuple[pd.DataFrame, pd.DataFrame, dict]:
    cfg = load_config(name)
    rng = np.random.default_rng(cfg["seed"])
    start = pd.Timestamp(cfg["start"])
    hours = np.arange(cfg["days"] * 24)
    day_frac = hours / 24.0
    hod = hours % 24
    parts, truth_parts = [], []
    counter = 0
    for product in cfg["products"]:
        evs = [e for e in cfg["events"] if e["product"] == product]
        p_defect = np.full(len(hours), cfg["base_defect_rate"])
        drift = np.zeros(len(hours))
        state = np.array(["nominal"] * len(hours), dtype=object)
        for e in evs:
            extra, shift = _episode_effect(e["type"], day_frac, e, rng)
            p_defect += extra
            drift += shift
            state[extra > 0.005] = "degraded"
            state[shift > 0] = "nuisance_drift"
        rate = np.where((hod >= 6) & (hod < 22), cfg["arrivals_per_hour_day"], cfg["arrivals_per_hour_night"]) * np.where((day_frac.astype(int) % 7) >= 5, 0.5, 1.0)
        counts = rng.poisson(rate)
        hour_index = np.repeat(hours, counts)
        n = len(hour_index)
        created = start + pd.to_timedelta(hour_index + rng.uniform(0, 1, n), unit="h")
        latent = rng.random(n) < p_defect[hour_index]
        m = cfg["margin"]
        qualified = product in QUALIFIED
        base = np.where(latent, m["defect_mean"], m["normal_mean"])
        margin = rng.normal(base + 0.45 * drift[hour_index] * (~latent), m["sd"]) if qualified else rng.normal(0.0, m["sd"], n)
        acq = cfg["acquisition"]
        brightness = rng.normal(acq["brightness_mean"] + acq["brightness_sd"] * drift[hour_index] * 1.5, acq["brightness_sd"])
        contrast = np.abs(rng.normal(acq["contrast_mean"] - acq["contrast_sd"] * 0.5 * drift[hour_index], acq["contrast_sd"]))
        rgb = rng.normal(np.array(acq["rgb_mean"])[None, :] + (brightness[:, None] - acq["brightness_mean"]) * 0.3, acq["rgb_sd"], (n, 3))
        inference = rng.lognormal(np.log(cfg["inference_ms"]["median"]), cfg["inference_ms"]["sigma"], n)
        # human review: more likely when the model is unsure (selection bias, as in active learning), delayed, noisy
        rv = cfg["review"]
        p_rev = np.clip(rv["fraction"] * np.exp(-rv["uncertainty_bias"] * np.abs(margin)) / np.mean(np.exp(-rv["uncertainty_bias"] * np.abs(margin))), 0, 0.9)
        reviewed = rng.random(n) < p_rev
        delay = np.minimum(rng.exponential(rv["mean_delay_h"], n), rv["max_delay_h"])
        wrong = rng.random(n) < rv["label_noise"]
        said_defect = np.where(wrong, ~latent, latent)
        verdict = np.where(reviewed, np.where(said_defect, "defect", "normal"), None).astype(object)
        known = pd.Series(created + pd.to_timedelta(delay + 0.01, unit="h")).where(reviewed)
        ids = [f"{name}-{counter + i:07d}" for i in range(n)]
        counter += n
        parts.append(pd.DataFrame({
            "event_id": ids, "origin": "synthetic", "provenance": f"simulator:{cfg['version']}", "scenario": name, "product": product, "created_at": created, "known_at": created,
            "qualification": "experimental_candidate" if qualified else "predictive_no_go", "flagged": (margin > 0) if qualified else np.zeros(n, dtype=bool), "margin": margin,
            "inference_ms": inference, "brightness": brightness, "contrast": contrast, "red": rgb[:, 0], "green": rgb[:, 1], "blue": rgb[:, 2], "verdict": verdict, "verdict_known_at": known.to_numpy()}))
        truth_parts.append(pd.DataFrame({"event_id": ids, "latent_defect": latent, "latent_state": state[hour_index]}))
    events = pd.concat(parts, ignore_index=True).sort_values("created_at").reset_index(drop=True)
    truth = pd.concat(truth_parts, ignore_index=True)
    for col in ("created_at", "known_at", "verdict_known_at"):
        events[col] = pd.to_datetime(events[col], utc=True)
    return events, truth, cfg


def write(name: str, out_root: Path) -> dict:
    """Write events, truth and a manifest under `<out_root>/<name>/`; the folder must live under a `synthetic` directory."""
    if "synthetic" not in out_root.parts:
        raise ValueError("synthetic data may only be written under a `synthetic` directory")
    events, truth, cfg = simulate(name)
    folder = out_root / name
    folder.mkdir(parents=True, exist_ok=True)
    events.to_parquet(folder / "events.parquet", index=False)
    truth.to_parquet(folder / "truth.parquet", index=False)
    sha = lambda p: hashlib.sha256(p.read_bytes()).hexdigest()  # noqa: E731
    manifest = {"origin": "synthetic", "real_data_used": False, "simulator_version": cfg["version"], "dataset": name, "seed": cfg["seed"], "days": cfg["days"], "events": len(events), "scenario_events": cfg["events"],
                "files": {"events.parquet": sha(folder / "events.parquet"), "truth.parquet": sha(folder / "truth.parquet")}, "scenarios_sha256": hashlib.sha256(SCENARIOS.read_bytes()).hexdigest(),
                "note": "SYNTHETIC: tests the pipeline and the protocol; says nothing about real performance. Latent truth is in truth.parquet only."}
    (folder / "manifest.json").write_text(json.dumps(manifest, indent=1), encoding="utf-8")
    return manifest
