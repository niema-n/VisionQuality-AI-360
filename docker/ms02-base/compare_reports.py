"""Compare two compare_envs.py reports against docs/refactoring/decoupling-tolerances.md.

Usage: python compare_reports.py OLD.json NEW.json
"""

import json
import sys

import numpy as np

SCORE_REL, MAP_ABS, SLOWER = 1e-6, 1e-5, 1.25


def main(old_path, new_path):
    old, new = (json.load(open(p, encoding="utf-8")) for p in (old_path, new_path))
    maps = [np.load(str(p).replace(".json", "-maps.npz")) for p in (old_path, new_path)]
    rows, failures = [], []
    index = {i["artefact"]: i for i in new["items"]}
    for a in old["items"]:
        b = index.get(a["artefact"])
        row = {
            "label": a["label"],
            "artefact": a["artefact"],
            "loaded_old": a["loaded"],
            "loaded_new": b and b["loaded"],
        }
        if not b or not a["loaded"] or not b["loaded"]:
            row["status"] = "FAIL_LOAD" if a["loaded"] != (b or {}).get("loaded") else "LOAD_ERROR_BOTH"
            row["errors"] = [a.get("error"), (b or {}).get("error")]
            failures.append(row)
            rows.append(row)
            continue
        row["sha256_same"] = a["sha256"] == b["sha256"]
        worst_s = worst_m = 0.0
        flipped = 0
        for x, y in zip(a["images"], b["images"], strict=True):
            rel = abs(x["score"] - y["score"]) / max(1.0, abs(x["score"]))
            worst_s = max(worst_s, rel)
            if x["decision"] != y["decision"]:
                flipped += 1
            key = f"{a['label']}|{a['artefact']}|{x['image']}".replace("/", "~")
            if key in maps[0].files:
                d = maps[0][key]
                e = maps[1][key]
                worst_m = max(worst_m, float(np.max(np.abs(d - e))) if d.shape == e.shape else float("inf"))
        row.update(
            images=len(a["images"]),
            worst_score_rel=worst_s,
            worst_map_abs=worst_m,
            flipped_decisions=flipped,
            median_ms_old=a["median_ms"],
            median_ms_new=b["median_ms"],
            slower_ratio=round(b["median_ms"] / a["median_ms"], 2),
        )
        ok = worst_s <= SCORE_REL and worst_m <= MAP_ABS and flipped == 0 and row["sha256_same"]
        row["status"] = "PASS" if ok else "FAIL"
        row["slow_flag"] = row["slower_ratio"] > SLOWER
        if not ok:
            failures.append(row)
        rows.append(row)
    summary = {
        "old": {k: old[k] for k in ("anomalib", "torch", "python")},
        "new": {k: new[k] for k in ("anomalib", "torch", "python")},
        "artefacts": len(rows),
        "passed": sum(r["status"] == "PASS" for r in rows),
        "failed": len(failures),
        "verdict": "GO" if rows and not failures else "NO-GO",
        "rows": rows,
    }
    print(json.dumps(summary, indent=1))


main(*sys.argv[1:3])
