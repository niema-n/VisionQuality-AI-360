# ruff: noqa: E501
"""L15ter.C/D - training and single evaluation on SYNTHETIC data, exactly as pre-registered in protocol.json. Runs in the isolated training image.

  train.py bench   # one small fit per family (train rows only): projected cost of the grid
  train.py fit     # baselines + grids on TRAIN, selection/calibration/threshold on VALIDATION only, then selection_lock.json. The test rows are never read.
  train.py test    # ONE evaluation after the lock: test split of campaign-A, robustness on control-0 / stress-B, rolling origin, SHAP, ablations. Refused if already run.

Nothing here is promoted, deployed or tracked as real data; every output says `origin: synthetic`, `promotable: false`."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import pickle
import resource
import sys
import time
from itertools import product as cartesian
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, "/repo")
from ml.l15ter import schemas  # noqa: E402

PROTOCOL = Path("/repo/ml/l15ter/protocol.json")
PREREG_PROTOCOL_SHA = "10ae75bf6ea3f6cc8d303b9d750a075f181114d27ffe12ee8bf887a6e17b8b7f"
DATA, OUT = Path("/data"), Path("/out")
MAIN, CONTROL, STRESS = "synthetic-campaign-A", "synthetic-control-0", "synthetic-stress-B"
SEED = 42
SMOKE = os.environ.get("L15TER_SMOKE") == "1"  # code-path check on the control dataset standing in for the main one: first config per family, separate output, NOT a result
if SMOKE:
    MAIN, OUT = CONTROL, Path("/out/smoke")
FEATURES = list(schemas.FEATURES)
BUDGET_CPU_S = 2 * 3600
T0 = pd.Timestamp("2026-01-01T00:00:00", tz="UTC")


def sha(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def protocol() -> dict:
    if sha(PROTOCOL) != PREREG_PROTOCOL_SHA:
        raise SystemExit("protocol.json differs from the pre-registered one: stop")
    return json.loads(PROTOCOL.read_text(encoding="utf-8"))


def load(name: str, splits: tuple[str, ...]) -> pd.DataFrame:
    """Eligible rows of the requested splits only. Rows of any other split are dropped HERE and never held."""
    panel = pd.read_parquet(DATA / name / "panel.parquet")
    split = pd.read_parquet(DATA / name / "splits.parquet")["split"].to_numpy()
    keep = np.isin(split, splits) & panel["eligible"].to_numpy()
    out = panel.loc[keep].reset_index(drop=True)
    out["split"] = split[keep]
    return out


def xy(df: pd.DataFrame, cols=None):
    return df[cols or FEATURES].astype(float), df["y_observable"].astype(int).to_numpy()


# ------------------------------------------------------------------------------------------------ models
def make_model(family: str, params: dict, pos_weight: float):
    from lightgbm import LGBMClassifier
    from sklearn.ensemble import RandomForestClassifier
    from xgboost import XGBClassifier

    if family == "RF":
        return RandomForestClassifier(**params, n_jobs=4, random_state=SEED)
    if family == "XGB":
        return XGBClassifier(**params, scale_pos_weight=pos_weight, n_jobs=4, random_state=SEED, eval_metric="aucpr", tree_method="hist", verbosity=0)
    if family == "LGBM":
        return LGBMClassifier(**params, scale_pos_weight=pos_weight, n_jobs=4, random_state=SEED, verbose=-1, deterministic=True, force_row_wise=True)
    raise KeyError(family)


def grid(spec: dict):
    if SMOKE:
        spec = {k: (v[:1] if isinstance(v, list) else v) for k, v in spec.items()}
    keys = [k for k, v in spec.items() if isinstance(v, list)]
    fixed = {k: v for k, v in spec.items() if not isinstance(v, list) and k != "scale_pos_weight"}
    for combo in cartesian(*[spec[k] for k in keys]):
        yield {**fixed, **dict(zip(keys, combo, strict=True))}


class LogisticBaseline:
    """B3: median imputation and standardisation fitted on TRAIN only, L2 logistic regression."""

    def __init__(self, C: float):
        from sklearn.linear_model import LogisticRegression
        from sklearn.preprocessing import StandardScaler

        self.C, self.scaler, self.model = C, StandardScaler(), LogisticRegression(C=C, class_weight="balanced", max_iter=2000)

    def fit(self, X, y):
        self.medians = X.median()
        self.scaler.fit(X.fillna(self.medians))
        self.model.fit(self.scaler.transform(X.fillna(self.medians)), y)
        return self

    def predict_proba(self, X):
        return self.model.predict_proba(self.scaler.transform(X.fillna(self.medians)))


class RuleScore:
    """B1 / B2: a rule on one feature. The score is the feature itself; B0 is a constant."""

    def __init__(self, column: str | None, constant: float | None = None):
        self.column, self.constant = column, constant

    def predict_proba(self, X):
        s = np.full(len(X), self.constant) if self.column is None else X[self.column].fillna(0.0).to_numpy()
        return np.column_stack([1 - s, s])


# ------------------------------------------------------------------------------------------------ metrics
def pr_auc(y, score):
    from sklearn.metrics import average_precision_score

    return float(average_precision_score(y, score)) if 0 < y.sum() < len(y) else float("nan")


def ece(y, prob, bins=10):
    edges = np.linspace(0, 1, bins + 1)
    idx = np.clip(np.digitize(prob, edges[1:-1]), 0, bins - 1)
    return float(sum((idx == b).mean() * abs(y[idx == b].mean() - prob[idx == b].mean()) for b in range(bins) if (idx == b).any()))


def best_f1_threshold(y, prob):
    from sklearn.metrics import precision_recall_curve

    p, r, t = precision_recall_curve(y, prob)
    f1 = 2 * p[:-1] * r[:-1] / np.maximum(p[:-1] + r[:-1], 1e-12)
    i = int(np.nanargmax(f1)) if len(f1) else 0
    return float(t[i]) if len(t) else 0.5, float(f1[i]) if len(f1) else 0.0


def at_threshold(y, prob, thr):
    from sklearn.metrics import brier_score_loss, f1_score, matthews_corrcoef, precision_score, recall_score

    pred = prob >= thr
    return {"threshold": thr, "recall": float(recall_score(y, pred, zero_division=0)), "precision": float(precision_score(y, pred, zero_division=0)), "f1": float(f1_score(y, pred, zero_division=0)),
            "mcc": float(matthews_corrcoef(y, pred)) if pred.any() and (~pred).any() else 0.0, "brier": float(brier_score_loss(y, np.clip(prob, 0, 1))), "ece10": ece(y, prob), "alerts": int(pred.sum()), "false_alerts": int((pred & (y == 0)).sum()),
            "n": int(len(y)), "positives": int(y.sum())}


def latency(model, X, reps=30):
    """p50/p95 milliseconds per 1000 rows, single CPU thread, features precomputed."""
    for attr in ("n_jobs", "nthread"):
        if hasattr(model, "set_params"):
            try:
                model.set_params(**{attr: 1})
            except ValueError:
                pass
    rows = X.sample(1000, replace=len(X) < 1000, random_state=SEED)
    times = []
    for _ in range(reps):
        t = time.perf_counter()
        model.predict_proba(rows)
        times.append((time.perf_counter() - t) * 1000)
    return {"p50_ms_per_1000": float(np.median(times)), "p95_ms_per_1000": float(np.quantile(times, 0.95))}


def rss_mib() -> float:
    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024


# ------------------------------------------------------------------------------------------------ bench
def bench() -> int:
    p = protocol()
    train = load(MAIN, ("train",))
    X, y = xy(train)
    pos = float((y == 0).sum() / max((y == 1).sum(), 1))
    out = {"train_rows": len(train), "positives": int(y.sum()), "families": {}}
    total = 0.0
    for m in p["models"]:
        configs = list(grid(m["grid"]))
        largest = max(configs, key=lambda c: sum(v for v in c.values() if isinstance(v, int | float) and not isinstance(v, bool)))
        t = time.perf_counter()
        make_model(m["id"], largest, pos).fit(X, y)
        one = time.perf_counter() - t
        out["families"][m["id"]] = {"configs": len(configs), "largest_config_fit_s": round(one, 2), "projected_grid_s_upper": round(one * len(configs), 1)}
        total += one * len(configs)
    out["projected_total_s_upper"] = round(total + 60, 1)
    out["budget_s"] = BUDGET_CPU_S
    out["within_budget"] = out["projected_total_s_upper"] < BUDGET_CPU_S / 4
    out["peak_rss_mib"] = round(rss_mib(), 1)
    OUT.mkdir(exist_ok=True)
    (OUT / "bench.json").write_text(json.dumps(out, indent=1), encoding="utf-8")
    print(json.dumps(out, indent=1))
    return 0 if out["within_budget"] else 3


# ------------------------------------------------------------------------------------------------ fit
def fit() -> int:
    p = protocol()
    if (OUT / "selection_lock.json").exists():
        raise SystemExit("selection_lock.json already exists: the selection is final")
    started = time.perf_counter()
    cpu0 = time.process_time()
    data = load(MAIN, ("train", "validation"))
    train, val = data[data["split"] == "train"], data[data["split"] == "validation"]
    Xtr, ytr = xy(train)
    Xva, yva = xy(val)
    pos = float((ytr == 0).sum() / max((ytr == 1).sum(), 1))
    models, records, selected = {}, [], {}
    models["B0"] = RuleScore(None, float(ytr.mean()))
    models["B1"] = RuleScore("reviewed_defect_rate_72h")
    models["B2"] = RuleScore("flag_rate_24h")
    best_c, best = None, None
    for C in p["baselines"][3]["params"]["C"]:
        lr = LogisticBaseline(C).fit(Xtr, ytr)
        s = lr.predict_proba(Xva)[:, 1]
        records.append({"id": "B3", "params": {"C": C}, "val_pr_auc": pr_auc(yva, s), "val_brier": float(((s - yva) ** 2).mean())})
        if best is None or (records[-1]["val_pr_auc"], -records[-1]["val_brier"]) > (best["val_pr_auc"], -best["val_brier"]):
            best, best_c = records[-1], lr
    models["B3"] = best_c
    selected["B3"] = best["params"]
    for m in p["models"]:
        top = None
        for params in grid(m["grid"]):
            t = time.perf_counter()
            model = make_model(m["id"], params, pos).fit(Xtr, ytr)
            s = model.predict_proba(Xva)[:, 1]
            rec = {"id": m["id"], "params": params, "val_pr_auc": pr_auc(yva, s), "val_brier": float(((s - yva) ** 2).mean()), "fit_s": round(time.perf_counter() - t, 2)}
            records.append(rec)
            if top is None or (rec["val_pr_auc"], -rec["val_brier"]) > (top["rec"]["val_pr_auc"], -top["rec"]["val_brier"]):
                top = {"rec": rec, "model": model}
            if time.process_time() - cpu0 > BUDGET_CPU_S:
                raise SystemExit("CPU budget exceeded: stop")
        models[m["id"]], selected[m["id"]] = top["model"], top["rec"]["params"]
    # candidate = best MODEL family on validation PR-AUC (ties by Brier); best baseline likewise among B1/B2/B3
    def val_pr(i):
        return pr_auc(yva, models[i].predict_proba(Xva)[:, 1])

    def val_brier(i):
        return float(((models[i].predict_proba(Xva)[:, 1] - yva) ** 2).mean())

    candidate = max(("RF", "XGB", "LGBM"), key=lambda i: (val_pr(i), -val_brier(i)))
    best_baseline = max(("B1", "B2", "B3"), key=lambda i: (val_pr(i), -val_brier(i)))
    # calibration (isotonic) and decision threshold on VALIDATION only; B1 keeps its rule threshold (tau)
    from sklearn.isotonic import IsotonicRegression

    calibrators, thresholds, validation = {}, {}, {}
    for i, model in models.items():
        s = model.predict_proba(Xva)[:, 1]
        if i == "B1":
            calibrators[i], thresholds[i] = None, float(p["target"]["tau"])
            prob = s
        elif i == "B0":
            calibrators[i], thresholds[i] = None, 0.0
            prob = s
        else:
            iso = IsotonicRegression(y_min=0, y_max=1, out_of_bounds="clip").fit(s, yva)
            calibrators[i] = iso
            prob = iso.predict(s)
            thresholds[i], _ = best_f1_threshold(yva, prob)
        validation[i] = {"pr_auc": pr_auc(yva, s), **at_threshold(yva, prob, thresholds[i])}
    OUT.mkdir(exist_ok=True)
    artefacts = {"models": models, "calibrators": calibrators, "thresholds": thresholds, "features": FEATURES}
    path = OUT / "fitted.pkl"
    path.write_bytes(pickle.dumps(artefacts, protocol=4))
    lock = {"locked_at": pd.Timestamp.now("UTC").isoformat(), "protocol_sha256": PREREG_PROTOCOL_SHA, "origin": "synthetic", "promotable": False, "candidate": candidate, "candidate_params": selected[candidate], "best_baseline": best_baseline,
            "selected_params": selected, "thresholds": thresholds, "validation": validation, "fitted_pkl_sha256": sha(path), "panel_sha256": {n: sha(DATA / n / "panel.parquet") for n in dict.fromkeys((MAIN, CONTROL, STRESS))},
            "splits_sha256": {n: sha(DATA / n / "splits.parquet") for n in dict.fromkeys((MAIN, CONTROL, STRESS))}, "features": FEATURES, "train_rows": len(train), "validation_rows": len(val), "test_rows_read": 0,
            "selection_rule": p["selection"]["rule"], "cpu_seconds": round(time.process_time() - cpu0, 1), "wall_seconds": round(time.perf_counter() - started, 1), "peak_rss_mib": round(rss_mib(), 1)}
    (OUT / "grid_results.json").write_text(json.dumps(records, indent=1), encoding="utf-8")
    (OUT / "selection_lock.json").write_text(json.dumps(lock, indent=1), encoding="utf-8")
    print(json.dumps({k: lock[k] for k in ("candidate", "candidate_params", "best_baseline", "thresholds", "cpu_seconds", "wall_seconds", "peak_rss_mib", "test_rows_read")}, indent=1))
    return 0


# ------------------------------------------------------------------------------------------------ test
def episode_type(product: str, t: pd.Series, scenarios: dict, dataset: str) -> pd.Series:
    """Scenario type whose window overlaps the next 24 h of the row (descriptive label for slices, never a feature)."""
    kind = pd.Series("none", index=t.index, dtype="object")
    day = (t - T0) / pd.Timedelta(days=1)
    for e in scenarios["datasets"][dataset.removeprefix("synthetic-")]["events"]:
        if e["product"] != product:
            continue
        end = e["start_day"] + e["duration_days"] + (4 if e["type"] == "gradual_degradation" else 0)
        kind[(day + 1 > e["start_day"]) & (day < end)] = e["type"]
    return kind


def block_bootstrap(y, scores: dict, blocks: np.ndarray, reps=1000):
    rng = np.random.default_rng(SEED)
    ids = np.unique(blocks)
    index = {b: np.where(blocks == b)[0] for b in ids}
    draws = {k: [] for k in scores}
    for _ in range(reps):
        pick = np.concatenate([index[b] for b in rng.choice(ids, len(ids))])
        if 0 < y[pick].sum() < len(pick):
            for k, s in scores.items():
                draws[k].append(pr_auc(y[pick], s[pick]))
    return {k: np.array(v) for k, v in draws.items()}


def ci(a):
    return [float(np.quantile(a, 0.025)), float(np.quantile(a, 0.975))] if len(a) else [float("nan")] * 2


def test() -> int:
    p = protocol()
    lock = json.loads((OUT / "selection_lock.json").read_text(encoding="utf-8"))  # raises if the lock does not exist: no test before the lock
    marker = OUT / "test_opened.json"
    if marker.exists():
        raise SystemExit("the test split was already opened: single look")
    if lock["protocol_sha256"] != PREREG_PROTOCOL_SHA or sha(OUT / "fitted.pkl") != lock["fitted_pkl_sha256"]:
        raise SystemExit("the lock does not match the protocol or the fitted models: stop")
    for n in dict.fromkeys((MAIN, CONTROL, STRESS)):
        if sha(DATA / n / "panel.parquet") != lock["panel_sha256"][n] or sha(DATA / n / "splits.parquet") != lock["splits_sha256"][n]:
            raise SystemExit("a dataset changed after the lock: stop")
    marker.write_text(json.dumps({"opened_at": pd.Timestamp.now("UTC").isoformat(), "status": "started"}), encoding="utf-8")
    cpu0, wall0 = time.process_time(), time.perf_counter()
    art = pickle.loads((OUT / "fitted.pkl").read_bytes())  # our own artefact, hash-checked above
    models, cals, thr = art["models"], art["calibrators"], art["thresholds"]
    cand, base = lock["candidate"], lock["best_baseline"]
    scen = json.loads(Path("/repo/ml/l15ter/scenarios.json").read_text(encoding="utf-8"))

    def predict(i, X):
        s = models[i].predict_proba(X)[:, 1]
        return s, (cals[i].predict(s) if cals[i] is not None else s)

    result: dict = {"origin": "synthetic", "promotable": False, "candidate": cand, "best_baseline": base, "protocol_sha256": PREREG_PROTOCOL_SHA, "datasets": {}}
    for name in dict.fromkeys((MAIN, CONTROL, STRESS)):
        df = load(name, ("test",))
        X, y = xy(df)
        blocks = (((df["t"] - T0) / pd.Timedelta(days=7)).astype(int)).to_numpy()
        res: dict = {"rows": len(df), "positives": int(y.sum()), "prevalence": float(y.mean()), "models": {}}
        scores = {}
        for i in models:
            s, prob = predict(i, X)
            scores[i] = s
            res["models"][i] = {"pr_auc": pr_auc(y, s), **at_threshold(y, prob, thr[i])}
        draws = block_bootstrap(y, {i: scores[i] for i in ("B0", "B1", "B2", "B3", "RF", "XGB", "LGBM")}, blocks)
        for i in res["models"]:
            res["models"][i]["pr_auc_ci95"] = ci(draws[i])
        diff = draws[cand] - draws[base]
        res["candidate_minus_best_baseline"] = {"pr_auc": res["models"][cand]["pr_auc"] - res["models"][base]["pr_auc"], "ci95": ci(diff), "bootstrap_resamples_ok": int(len(diff))}
        res["prevalence_gap_candidate"] = abs(res["models"][cand]["pr_auc"] - res["prevalence"])
        if name == MAIN:
            s_c, prob_c = predict(cand, X)
            s_b, prob_b = predict(base, X)
            pred = prob_c >= thr[cand]
            oracle = df["y_oracle"].to_numpy()
            kind = pd.concat([episode_type(prod, df.loc[df["product"] == prod, "t"], scen, name) for prod in df["product"].unique()]).reindex(df.index)
            res["slices"] = {}
            for col, values in (("product", df["product"]), ("episode_type", kind)):
                for v in sorted(values.unique()):
                    m = (values == v).to_numpy()
                    res["slices"][f"{col}={v}"] = {"rows": int(m.sum()), "positives": int(y[m].sum()), "candidate_pr_auc": pr_auc(y[m], s_c[m]) if 0 < y[m].sum() < m.sum() else None, "baseline_pr_auc": pr_auc(y[m], s_b[m]) if 0 < y[m].sum() < m.sum() else None,
                                                    "alerts": int(pred[m].sum()), "false_alerts": int((pred[m] & (y[m] == 0)).sum())}
            days = max((df["t"].max() - df["t"].min()) / pd.Timedelta(days=1), 1)
            fa = pred & (y == 0)
            res["false_alerts"] = {"alerts": int(pred.sum()), "false_alerts": int(fa.sum()), "false_alert_share_of_alerts": float(fa.sum() / max(pred.sum(), 1)), "false_alerts_per_day_per_product": float(fa.sum() / days / df["product"].nunique()),
                                   "alerts_when_latent_truth_is_negative": int((pred & (oracle == 0)).sum()), "alerts_during_nuisance_drift_windows": int((pred & (kind == "nuisance_drift").to_numpy()).sum()),
                                   "false_alerts_during_nuisance_drift_windows": int((fa & (kind == "nuisance_drift").to_numpy()).sum())}
            from sklearn.metrics import precision_recall_curve

            pp, rr, tt = precision_recall_curve(y, prob_c)
            keep = np.linspace(0, len(pp) - 1, min(200, len(pp))).astype(int)
            res["pr_curve"] = {"precision": pp[keep].tolist(), "recall": rr[keep].tolist()}
            bins = np.linspace(0, 1, 11)
            idx = np.clip(np.digitize(prob_c, bins[1:-1]), 0, 9)
            res["calibration"] = [{"bin": b, "n": int((idx == b).sum()), "mean_predicted": float(prob_c[idx == b].mean()), "observed": float(y[idx == b].mean())} for b in range(10) if (idx == b).any()]
            res["latency"] = {i: latency(models[i], X) for i in ("B3", "RF", "XGB", "LGBM")}
            # SHAP on a sample of the test rows (explanation only)
            import shap

            sample = X.sample(min(400, len(X)), random_state=SEED)
            values = shap.TreeExplainer(models[cand]).shap_values(sample)
            arr = np.asarray(values[1] if isinstance(values, list) else values)
            if arr.ndim == 3:
                arr = arr[:, :, 1]
            mean_abs = np.abs(arr).mean(0)
            res["shap"] = {"mean_abs": dict(sorted(zip(FEATURES, mean_abs.tolist(), strict=True), key=lambda kv: -kv[1])), "by_group": {g: float(sum(mean_abs[FEATURES.index(f)] for f in fs)) for g, fs in schemas.FEATURE_GROUPS.items()}}
            np.save(OUT / "shap_values.npy", arr)
            sample.to_parquet(OUT / "shap_sample.parquet")
            # ablations with the LOCKED hyper-parameters (refit on train); PR-AUC on validation and test, descriptive only
            data = load(MAIN, ("train", "validation"))
            tr, va = data[data["split"] == "train"], data[data["split"] == "validation"]
            ytr, yva = tr["y_observable"].astype(int).to_numpy(), va["y_observable"].astype(int).to_numpy()
            pos = float((ytr == 0).sum() / max((ytr == 1).sum(), 1))
            groups = schemas.FEATURE_GROUPS
            subsets = {"all": FEATURES, "without_human_feedback": [f for f in FEATURES if f not in groups["human_feedback"]], "without_model_signal": [f for f in FEATURES if f not in groups["model_signal"]], "calendar_only": groups["calendar"]}
            res["ablation"] = {}
            for label, cols in subsets.items():
                mdl = make_model(cand, lock["candidate_params"], pos).fit(tr[cols].astype(float), ytr)
                res["ablation"][label] = {"features": len(cols), "val_pr_auc": pr_auc(yva, mdl.predict_proba(va[cols].astype(float))[:, 1]), "test_pr_auc": pr_auc(y, mdl.predict_proba(X[cols])[:, 1])}
            # rolling origin: 3 expanding folds, locked hyper-parameters, same embargo
            full = pd.read_parquet(DATA / name / "panel.parquet")
            full = full[full["eligible"]].reset_index(drop=True)
            span = (full["t"].min(), full["t"].max())
            folds = []
            for lo, hi in ((0.50, 0.65), (0.65, 0.80), (0.80, 1.00)):
                a, b = span[0] + (span[1] - span[0]) * lo, span[0] + (span[1] - span[0]) * hi
                trn = full[full["t"] <= a - pd.Timedelta(days=4)]
                tst = full[(full["t"] > a) & (full["t"] <= b)]
                yt, ys = trn["y_observable"].astype(int).to_numpy(), tst["y_observable"].astype(int).to_numpy()
                mdl = make_model(cand, lock["candidate_params"], float((yt == 0).sum() / max((yt == 1).sum(), 1))).fit(trn[FEATURES].astype(float), yt)
                folds.append({"test_from": str(a), "test_to": str(b), "train_rows": len(trn), "test_rows": len(tst), "positives": int(ys.sum()), "candidate_pr_auc": pr_auc(ys, mdl.predict_proba(tst[FEATURES].astype(float))[:, 1]),
                              "persistence_pr_auc": pr_auc(ys, tst["reviewed_defect_rate_72h"].fillna(0).to_numpy()), "flag_rate_pr_auc": pr_auc(ys, tst["flag_rate_24h"].fillna(0).to_numpy()), "prevalence": float(ys.mean())})
            res["rolling_origin"] = folds
        result["datasets"][name] = res
        if name in (CONTROL, STRESS):  # refit control: the locked configuration trained on this dataset's own train split (a pipeline that finds nothing where nothing exists)
            d = load(name, ("train",))
            yt = d["y_observable"].astype(int).to_numpy()
            mdl = make_model(cand, lock["candidate_params"], float((yt == 0).sum() / max((yt == 1).sum(), 1))).fit(d[FEATURES].astype(float), yt)
            res["refit_on_own_train"] = {"pr_auc": pr_auc(y, mdl.predict_proba(X)[:, 1]), "prevalence": float(y.mean())}
    main, ctrl = result["datasets"][MAIN], result["datasets"][CONTROL]
    dec = p["decision"]
    delta = main["candidate_minus_best_baseline"]
    result["decision"] = {"rule": dec["exploratory_go"], "candidate_beats_best_baseline_by_0.05": bool(delta["pr_auc"] >= 0.05), "difference_ci_above_zero": bool(delta["ci95"][0] > 0),
                          "brier_not_worse": bool(main["models"][cand]["brier"] <= main["models"][base]["brier"]), "control_within_prevalence_pm_0.03_locked_model": bool(ctrl["prevalence_gap_candidate"] <= 0.03),
                          "control_within_prevalence_pm_0.03_refit": bool(abs(ctrl["refit_on_own_train"]["pr_auc"] - ctrl["prevalence"]) <= 0.03), "leakage_gates": "see design_checks.json and the unit tests",
                          "scientific_qualification": "NO-GO (synthetic data only)"}
    result["decision"]["exploratory_go"] = bool(all(v for k, v in result["decision"].items() if isinstance(v, bool)))
    result["resources"] = {"cpu_seconds": round(time.process_time() - cpu0, 1), "wall_seconds": round(time.perf_counter() - wall0, 1), "peak_rss_mib": round(rss_mib(), 1)}
    (OUT / "result_test.json").write_text(json.dumps(result, indent=1, default=float), encoding="utf-8")
    marker.write_text(json.dumps({"opened_at": json.loads(marker.read_text())["opened_at"], "status": "done"}), encoding="utf-8")
    print(json.dumps({"decision": result["decision"], "candidate": cand, "baseline": base, "main": {k: main[k] for k in ("rows", "positives", "prevalence")}, "delta": delta, "resources": result["resources"]}, indent=1, default=float))
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("phase", choices=("bench", "fit", "test"))
    return {"bench": bench, "fit": fit, "test": test}[ap.parse_args().phase]()


if __name__ == "__main__":
    raise SystemExit(main())
