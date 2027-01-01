# ruff: noqa: E501
"""Pandera contracts of the L15ter datasets. A dataset has ONE origin (`real` or `synthetic`): mixing is a schema error, not a convention."""
from __future__ import annotations

import pandas as pd
import pandera.pandas as pa
from pandera import Check, Column

ORIGINS = ("real", "synthetic")
PRODUCT = r"^[a-z0-9][a-z0-9_-]{0,39}$"
VERDICTS = ("normal", "defect", "unresolved")
LATENT_COLUMNS = ("latent_defect", "latent_state")  # exist ONLY in the truth file of a simulation, never in events or features
TS = "datetime64[ns, UTC]"


def _single(series: pd.Series) -> bool:
    return series.nunique() <= 1


EVENTS = pa.DataFrameSchema(
    {
        "event_id": Column(str, unique=True),
        "origin": Column(str, Check.isin(ORIGINS)),
        "provenance": Column(str),  # e.g. "ms01_lab_dataset_not_production", "simulator:l15ter-1"
        "scenario": Column(str),
        "product": Column(str, Check.str_matches(PRODUCT)),
        "created_at": Column(TS),
        "known_at": Column(TS),  # when the event could be known (inspection time)
        "qualification": Column(str, Check.isin(["experimental_candidate", "predictive_no_go"])),
        "flagged": Column(bool),
        "margin": Column(float, nullable=False),  # (raw_score - threshold) / |threshold|
        "inference_ms": Column(float, Check.ge(0)),
        "brightness": Column(float),
        "contrast": Column(float, Check.ge(0)),
        "red": Column(float),
        "green": Column(float),
        "blue": Column(float),
        "verdict": Column(object, nullable=True, checks=Check(lambda s: s.dropna().isin(VERDICTS).all(), error="unknown human verdict")),
        "verdict_known_at": Column(TS, nullable=True),
    },
    checks=[
        Check(lambda d: _single(d["origin"]), error="a dataset must have a single origin (real OR synthetic)"),
        Check(lambda d: (d["known_at"] >= d["created_at"]).all(), error="an event cannot be known before it happens"),
        Check(lambda d: ((d["verdict"].isna()) == (d["verdict_known_at"].isna())).all(), error="verdict and verdict_known_at go together"),
        Check(lambda d: (d["verdict_known_at"].dropna() > d.loc[d["verdict_known_at"].notna(), "created_at"]).all(), error="a verdict cannot precede its inspection"),
        Check(lambda d: not any(c in d.columns for c in LATENT_COLUMNS), error="latent truth must never sit in the events table"),
        Check(lambda d: ((d["provenance"].str.startswith("simulator:")) == (d["origin"] == "synthetic")).all(), error="synthetic <=> simulator provenance"),
    ],
    strict=True,
    coerce=True,
)

TRUTH = pa.DataFrameSchema(
    {"event_id": Column(str, unique=True), "latent_defect": Column(bool), "latent_state": Column(str, Check.isin(["nominal", "degraded", "nuisance_drift"]))},
    strict=True, coerce=True,
)

# Feature columns: everything here is computed from events known at or before the row's time t, over trailing windows.
WINDOWS = (6, 24, 72)
FEATURES = (
    [f"n_{w}h" for w in WINDOWS] + [f"flag_rate_{w}h" for w in WINDOWS] + [f"margin_mean_{w}h" for w in WINDOWS] + [f"margin_std_{w}h" for w in WINDOWS] + ["margin_p90_24h"]
    + ["brightness_mean_24h", "contrast_mean_24h", "red_mean_24h", "green_mean_24h", "blue_mean_24h", "brightness_z_24h", "contrast_z_24h", "ks_margin_24h_vs_14d", "inference_ms_p95_24h", "flag_rate_change_24h"]
    + ["reviewed_n_72h", "reviewed_defect_rate_72h", "review_backlog_n", "review_backlog_oldest_h"]
    + ["hour_sin", "hour_cos", "dow_sin", "dow_cos"]
)
FEATURE_GROUPS = {
    "volume": [f for f in FEATURES if f.startswith("n_")],
    "model_signal": [f for f in FEATURES if f.startswith(("flag_rate", "margin_", "ks_margin"))],
    "acquisition": [f for f in FEATURES if f.startswith(("brightness", "contrast", "red_", "green_", "blue_", "inference_ms"))],
    "human_feedback": [f for f in FEATURES if f.startswith(("reviewed_", "review_backlog"))],
    "calendar": [f for f in FEATURES if f.startswith(("hour_", "dow_"))],
}
assert sorted(sum(FEATURE_GROUPS.values(), [])) == sorted(FEATURES)
assert not any(c.startswith(("y_", "next_", "n_next")) for c in FEATURES), "a feature name must never look like a target"

PANEL = pa.DataFrameSchema(
    {
        "origin": Column(str, Check.isin(ORIGINS)),
        "scenario": Column(str),
        "product": Column(str, Check.str_matches(PRODUCT)),
        "t": Column(TS),
        **{name: Column(float, nullable=True) for name in FEATURES},
        "n_next": Column(int, Check.ge(0)),  # events created in (t, t+H]: audit only, never a feature
        "reviewed_next": Column(int, Check.ge(0)),
        "y_observable": Column("Int64", Check.isin([0, 1]), nullable=True),  # human-confirmed defect rate in (t, t+H] >= tau, once the labels are mature
        "y_oracle": Column("Int64", Check.isin([0, 1]), nullable=True),  # latent truth, SIMULATION ONLY (null for real data)
        "eligible": Column(bool),
    },
    checks=[
        Check(lambda d: d["origin"].nunique() <= 1, error="a panel must have a single origin"),
        Check(lambda d: (d["origin"] == "synthetic").all() or d["y_oracle"].isna().all(), error="real data has no oracle target"),
        Check(lambda d: d["y_observable"].notna().eq(d["eligible"]).all(), error="eligible <=> observable target defined"),
    ],
    strict=True,
    coerce=True,
)
