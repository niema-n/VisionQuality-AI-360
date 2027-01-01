# ruff: noqa: E501
"""L15C.3 T6 - deterministic DEV / CONFIRM split of the official Screw test cohort, from the Gold manifest only (no image is opened).

POST HOC and DISCLOSED: all 160 images were scored by the frozen PatchCore in L08, so neither half is blind to that model. The split
exists so that variants can be chosen on DEV and looked at once on CONFIRM; it does NOT make the cohort an independent confirmation.
Duplicate groups stay together; every defect type (and the normals) is split ~50/50 with a fixed seed.
"""
import hashlib
import json
import random
from pathlib import Path

import pandas as pd

SEED = 42


def main() -> None:
    gold = next(Path("evidence/ms03-l06/gold/mvtec_ad-screw").iterdir())
    df = pd.read_parquet(gold / "test-official.parquet")[["image_id", "defect_type", "duplicate_group", "label"]]
    rng = random.Random(SEED)
    split = {}
    for _, g in df.groupby("defect_type"):
        groups = sorted(g.duplicate_group.unique())
        rng.shuffle(groups)
        for i, grp in enumerate(groups):
            part = "dev" if i % 2 == 0 else "confirm"
            for image_id in g[g.duplicate_group == grp].image_id:
                split[image_id] = part
    df["part"] = df.image_id.map(split)
    summary = {p: {"n": int((df.part == p).sum()), "anomalous": int(((df.part == p) & (df.label == "anomalous")).sum()), "by_defect": df[df.part == p].defect_type.value_counts().sort_index().to_dict()} for p in ("dev", "confirm")}
    payload = {"purpose": "post-hoc exploratory split of an already-exposed cohort; not an independent confirmation", "gold_version": gold.name, "seed": SEED, "summary": summary,
               "dev": sorted(df[df.part == "dev"].image_id), "confirm": sorted(df[df.part == "confirm"].image_id)}
    out = Path("experiments/l15c3/screw_dev_confirm_split.json")
    out.write_text(json.dumps(payload, indent=1), encoding="utf-8")
    print(json.dumps(summary), hashlib.sha256(out.read_bytes()).hexdigest())
    assert not set(payload["dev"]) & set(payload["confirm"]) and len(payload["dev"]) + len(payload["confirm"]) == len(df)


if __name__ == "__main__":
    main()
