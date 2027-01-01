# ruff: noqa: E501
"""L15ter pipeline guarantees: schemas refuse mixing and leaks, features are leak-free, targets follow the protocol, splits are chronological with an embargo,
the simulator is reproducible and strictly synthetic, the protocol is locked. Run where pandas, pandera and pyarrow exist (the MS03 image)."""
import hashlib
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pandera.errors as pe
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from ml.l15ter import features, schemas, simulator  # noqa: E402

SCHEMA_FAIL = (pe.SchemaError, pe.SchemaErrors)
PROTOCOL = Path(__file__).resolve().parents[1] / "protocol.json"
PROTOCOL_SHA256 = "10ae75bf6ea3f6cc8d303b9d750a075f181114d27ffe12ee8bf887a6e17b8b7f"  # the pre-registered protocol: changing the file without a new version fails this test


@pytest.fixture(scope="module")
def sim():
    events, truth, _ = simulator.simulate("campaign-A")
    start = events["created_at"].min()
    small = events[events["created_at"] < start + pd.Timedelta(days=30)].reset_index(drop=True)
    return small, truth


@pytest.fixture(scope="module")
def panel(sim):
    return features.build_panel(sim[0], truth=sim[1])


def one(events, **changes):
    out = events.head(3).copy()
    for k, v in changes.items():
        out[k] = v
    return out


# ---------------------------------------------------------------------------------------------- schemas
def test_valid_synthetic_events_and_panel_pass(sim, panel):
    schemas.EVENTS.validate(sim[0])
    schemas.TRUTH.validate(sim[1])
    schemas.PANEL.validate(panel)


def test_mixing_origins_or_leaking_latent_truth_is_a_schema_error(sim):
    events = sim[0].head(50).copy()
    mixed = events.copy()
    mixed.loc[mixed.index[:2], "origin"] = "real"
    with pytest.raises(SCHEMA_FAIL):
        schemas.EVENTS.validate(mixed)
    leaked = events.assign(latent_defect=True)
    with pytest.raises(SCHEMA_FAIL):
        schemas.EVENTS.validate(leaked)
    wrong_provenance = events.assign(provenance="ms01_lab_dataset_not_production")  # synthetic rows claiming a real provenance
    with pytest.raises(SCHEMA_FAIL):
        schemas.EVENTS.validate(wrong_provenance)


def test_time_travel_in_events_is_refused(sim):
    events = sim[0].head(50).copy()
    early = events.copy()
    early["known_at"] = early["created_at"] - pd.Timedelta(hours=1)
    with pytest.raises(SCHEMA_FAIL):
        schemas.EVENTS.validate(early)
    verdict = events[events["verdict"].notna()].head(5).copy()
    verdict["verdict_known_at"] = verdict["created_at"] - pd.Timedelta(hours=2)
    with pytest.raises(SCHEMA_FAIL):
        schemas.EVENTS.validate(verdict)
    half = events.copy()
    half.loc[half.index[half["verdict"].notna()][0], "verdict_known_at"] = pd.NaT
    with pytest.raises(SCHEMA_FAIL):
        schemas.EVENTS.validate(half)


def test_a_real_panel_can_have_no_oracle_target(panel):
    real = panel.assign(origin="real")
    with pytest.raises(SCHEMA_FAIL):
        schemas.PANEL.validate(real)
    schemas.PANEL.validate(real.assign(y_oracle=pd.array([pd.NA] * len(real), dtype="Int64")))


# ---------------------------------------------------------------------------------------------- leakage gates
def pick_t(panel):
    row = panel[(panel["product"] == "bottle") & panel["eligible"]].iloc[len(panel) // 6]
    return row["product"], row["t"]


def same_features(a, b, product, t):
    ra = a[(a["product"] == product) & (a["t"] == t)][list(schemas.FEATURES)].iloc[0]
    rb = b[(b["product"] == product) & (b["t"] == t)][list(schemas.FEATURES)].iloc[0]
    return np.allclose(ra.to_numpy(float), rb.to_numpy(float), equal_nan=True)


def test_features_at_t_ignore_every_event_after_t(sim, panel):
    product, t = pick_t(panel)
    events = sim[0]
    after = events["created_at"] > t
    altered = events.copy()
    altered.loc[after, "margin"] = altered.loc[after, "margin"] + 5.0
    altered.loc[after, "brightness"] = 0.0
    altered.loc[after, "flagged"] = ~altered.loc[after, "flagged"]
    altered.loc[after, "inference_ms"] = 9999.0
    rebuilt = features.build_panel(altered, truth=sim[1], data_end=events["created_at"].max())
    assert same_features(panel, rebuilt, product, t)


def test_features_at_t_ignore_the_target_window_and_verdicts_not_yet_known(sim, panel):
    product, t = pick_t(panel)
    events = sim[0]
    window = (events["created_at"] > t) & (events["created_at"] <= t + pd.Timedelta(hours=features.HORIZON_H))
    flipped = events.copy()
    flipped.loc[window & flipped["verdict"].notna(), "verdict"] = "defect"  # change every verdict of the target window
    late = flipped["verdict_known_at"] > t  # and every verdict that is not yet known at t, wherever it is
    flipped.loc[late, "verdict"] = "defect"
    rebuilt = features.build_panel(flipped, truth=sim[1], data_end=events["created_at"].max())
    assert same_features(panel, rebuilt, product, t)


def test_the_event_at_t_is_known_but_never_part_of_the_target():
    t0 = pd.Timestamp("2026-01-01T00:00:00", tz="UTC")
    base = {"origin": "synthetic", "provenance": "simulator:x", "scenario": "x", "product": "bottle", "qualification": "experimental_candidate", "flagged": False, "margin": -0.5, "inference_ms": 100.0, "brightness": 100.0, "contrast": 40.0,
            "red": 100.0, "green": 100.0, "blue": 100.0, "verdict": None, "verdict_known_at": pd.NaT}
    rows = [{**base, "event_id": f"e{i}", "created_at": t0 + pd.Timedelta(minutes=30 * i), "known_at": t0 + pd.Timedelta(minutes=30 * i)} for i in range(200)]
    events = pd.DataFrame(rows)
    panel = features.build_panel(events, data_end=events["created_at"].max())
    row = panel[panel["t"] == t0 + pd.Timedelta(hours=10)].iloc[0]  # an event sits exactly at 10:00 (i = 20)
    assert row["n_6h"] == 12 and row["n_next"] == 48  # (04:00, 10:00] holds 12 events including the one AT t; (10:00, 10:00+24h] holds 48 and not that one


# ---------------------------------------------------------------------------------------------- target
def synthetic_window(defects, reviewed, total=30):
    t0 = pd.Timestamp("2026-01-01T00:00:00", tz="UTC")
    rows = []
    for i in range(total + 40):
        created = t0 + pd.Timedelta(minutes=40 * i)
        in_next = i >= 40
        k = i - 40
        verdict = None
        if in_next and k < reviewed:
            verdict = "defect" if k < defects else "normal"
        rows.append({"event_id": f"e{i}", "origin": "synthetic", "provenance": "simulator:x", "scenario": "x", "product": "bottle", "created_at": created, "known_at": created, "qualification": "experimental_candidate",
                     "flagged": False, "margin": -0.4, "inference_ms": 100.0, "brightness": 100.0, "contrast": 40.0, "red": 100.0, "green": 100.0, "blue": 100.0, "verdict": verdict,
                     "verdict_known_at": created + pd.Timedelta(hours=1) if verdict else pd.NaT})
    return pd.DataFrame(rows)


@pytest.mark.parametrize(("defects", "reviewed", "expected"), [(4, 16, 1), (2, 16, 0), (3, 40, 0), (0, 16, 0), (4, 10, None)])
def test_target_follows_the_protocol_thresholds(defects, reviewed, expected):
    events = synthetic_window(defects, reviewed, total=60)
    end = events["created_at"].max() + pd.Timedelta(hours=200)  # every label mature
    panel = features.build_panel(events, data_end=end)
    row = panel[panel["t"] == pd.Timestamp("2026-01-01T00:00:00", tz="UTC") + pd.Timedelta(minutes=40 * 40 - 40)]
    if row.empty:
        row = panel.iloc[[0]]
    cell = row["y_observable"].iloc[0]
    if expected is None:
        assert pd.isna(cell)
    else:
        assert cell == expected and bool(row["eligible"].iloc[0]) is True


def test_labels_not_yet_mature_are_undefined_never_imputed(sim):
    events = sim[0]
    early_end = events["created_at"].max() - pd.Timedelta(hours=features.HORIZON_H + features.REVIEW_LAG_MAX_H - 1)
    panel = features.build_panel(events, data_end=early_end)
    last = panel[panel["t"] > early_end - pd.Timedelta(hours=1)]
    assert last["y_observable"].isna().all() and not last["eligible"].any()


def test_screw_is_excluded_and_real_style_panels_have_no_oracle(panel):
    assert "screw" not in set(panel["product"])
    events, _, _ = simulator.simulate("control-0")
    no_truth = features.build_panel(events[events["created_at"] < events["created_at"].min() + pd.Timedelta(days=12)].reset_index(drop=True))
    assert no_truth["y_oracle"].isna().all()


def test_the_control_dataset_has_no_latent_degradation():
    events, truth, _ = simulator.simulate("control-0")
    small = events[events["created_at"] < events["created_at"].min() + pd.Timedelta(days=25)].reset_index(drop=True)
    panel = features.build_panel(small, truth=truth)
    assert (panel["y_oracle"].dropna() == 0).all()  # only the 3 % base rate: nothing ever reaches tau


# ---------------------------------------------------------------------------------------------- split
def test_split_is_chronological_with_an_embargo(panel):
    split = features.chronological_split(panel)
    blocks = {s: panel.loc[split == s, "t"] for s in ("train", "validation", "test")}
    assert blocks["train"].max() < blocks["validation"].min() and blocks["validation"].max() < blocks["test"].min()
    gap = pd.Timedelta(days=4)
    assert blocks["validation"].min() - blocks["train"].max() >= gap - pd.Timedelta(hours=1) and blocks["test"].min() - blocks["validation"].max() >= gap - pd.Timedelta(hours=1)
    assert set(split.unique()) <= {"train", "validation", "test", "embargo"} and (split == "embargo").any()
    shuffled = panel.sample(frac=1, random_state=1)
    assert features.chronological_split(shuffled).sort_index().equals(split)  # row order never matters: time does


# ---------------------------------------------------------------------------------------------- simulator
def test_the_simulator_is_reproducible_and_strictly_synthetic(tmp_path):
    a, ta, _ = simulator.simulate("control-0")
    b, tb, _ = simulator.simulate("control-0")
    assert a.equals(b) and ta.equals(tb)
    assert (a["origin"] == "synthetic").all() and a["provenance"].str.startswith("simulator:").all() and not any(c in a.columns for c in schemas.LATENT_COLUMNS)
    with pytest.raises(ValueError):
        simulator.write("control-0", tmp_path / "datasets" / "ml")  # synthetic data refuses to be written outside a `synthetic` tree
    manifest = simulator.write("control-0", tmp_path / "synthetic" / "l15ter")
    assert manifest["origin"] == "synthetic" and manifest["real_data_used"] is False
    again = simulator.write("control-0", tmp_path / "other" / "synthetic")
    assert manifest["files"] == again["files"]  # byte-identical files from the same seed


def test_scenario_effects_are_visible_in_the_truth_and_nuisance_drift_is_not_a_defect():
    events, truth, _ = simulator.simulate("campaign-A")
    merged = events.merge(truth, on="event_id")
    bottle = merged[merged["product"] == "bottle"].copy()
    bottle["day"] = (bottle["created_at"] - merged["created_at"].min()).dt.days
    degraded = bottle[bottle["latent_state"] == "degraded"]["latent_defect"].mean()
    nominal = bottle[bottle["latent_state"] == "nominal"]["latent_defect"].mean()
    drifted = bottle[bottle["latent_state"] == "nuisance_drift"]
    assert degraded > 3 * nominal and abs(drifted["latent_defect"].mean() - nominal) < 0.02  # drift raises false alarms and shifts brightness, not the defect rate
    assert drifted["brightness"].mean() > bottle[bottle["latent_state"] == "nominal"]["brightness"].mean() + 3
    assert drifted["flagged"].mean() > bottle[bottle["latent_state"] == "nominal"]["flagged"].mean()


# ---------------------------------------------------------------------------------------------- protocol
def test_the_protocol_is_locked_and_complete():
    raw = PROTOCOL.read_bytes()
    assert hashlib.sha256(raw).hexdigest() == PROTOCOL_SHA256, "protocol.json changed: bump its version and the locked hash"
    p = json.loads(raw)
    assert [b["id"] for b in p["baselines"]] == ["B0", "B1", "B2", "B3"] and [m["id"] for m in p["models"]] == ["RF", "XGB", "LGBM"]
    assert p["status"] == "preregistered_not_run" and p["split"]["shuffle"] is False and p["split"]["embargo_days"] >= 4
    assert p["target"]["tau"] == features.TAU and p["target"]["min_reviewed_next"] == features.MIN_REVIEWED_NEXT and p["target"]["horizon_hours"] == features.HORIZON_H
    assert p["features"]["count"] == len(schemas.FEATURES) and p["decision"]["scientific_qualification"].startswith("NO-GO")
    for name in ("PR-AUC", "recall", "F1", "MCC", "Brier", "latency"):
        assert name in json.dumps(p["metrics"])
    assert len(p["leakage_gates"]) >= 7 and "screw" in json.dumps(p["scope_limits"]).lower()
