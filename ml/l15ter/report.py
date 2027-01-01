# ruff: noqa: E501
"""L15ter.D - figures from the single test evaluation (PR curve, calibration, SHAP). Reads /out only; SYNTHETIC data, labelled as such on every figure."""
from __future__ import annotations

import json
import os
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

SMOKE = os.environ.get("L15TER_SMOKE") == "1"
OUT = Path("/out/smoke" if SMOKE else "/out")
r = json.loads((OUT / "result_test.json").read_text(encoding="utf-8"))
main = r["datasets"]["synthetic-control-0" if SMOKE else "synthetic-campaign-A"]
mark = "SYNTHETIC data - not real performance"
fig, ax = plt.subplots(figsize=(5.2, 4.2))
ax.plot(main["pr_curve"]["recall"], main["pr_curve"]["precision"], label=f"{r['candidate']} (PR-AUC {main['models'][r['candidate']]['pr_auc']:.3f})")
ax.axhline(main["prevalence"], color="grey", ls="--", label=f"prevalence {main['prevalence']:.3f}")
ax.set(xlabel="recall", ylabel="precision", title="Precision-recall, campaign-A test", ylim=(0, 1.02))
ax.legend(loc="upper right")
fig.text(0.5, 0.01, mark, ha="center", fontsize=7, color="firebrick")
fig.tight_layout(rect=(0, 0.03, 1, 1))
fig.savefig(OUT / "pr_curve.png", dpi=110)
fig, ax = plt.subplots(figsize=(4.6, 4.2))
cal = main["calibration"]
ax.plot([0, 1], [0, 1], "k--", lw=1)
ax.plot([c["mean_predicted"] for c in cal], [c["observed"] for c in cal], "o-", label=f"ECE {main['models'][r['candidate']]['ece10']:.3f}")
ax.set(xlabel="predicted probability (calibrated on validation)", ylabel="observed frequency", title="Calibration, campaign-A test")
ax.legend()
fig.text(0.5, 0.01, mark, ha="center", fontsize=7, color="firebrick")
fig.tight_layout(rect=(0, 0.03, 1, 1))
fig.savefig(OUT / "calibration.png", dpi=110)
shap = main["shap"]["mean_abs"]
top = list(shap.items())[:12][::-1]
fig, ax = plt.subplots(figsize=(6, 4.4))
ax.barh([k for k, _ in top], [v for _, v in top])
ax.set(xlabel="mean |SHAP|", title=f"Top features of {r['candidate']} (explanation, not selection)")
fig.text(0.5, 0.01, mark, ha="center", fontsize=7, color="firebrick")
fig.tight_layout(rect=(0, 0.03, 1, 1))
fig.savefig(OUT / "shap_top.png", dpi=110)
print(json.dumps({"figures": ["pr_curve.png", "calibration.png", "shap_top.png"], "shap_by_group": main["shap"]["by_group"]}))
