"""Build the EXPLORATORY Colab bundle: train and valid only, admissible sources only, nothing trained or uploaded.

  build_exploratory.py --source KEY=DIR ... --assignments A.csv --groups G.csv --out DIR --template T.json
                       [--alias SHORT=KEY ...] [--max-side 960]
KEY is a source of external_sources.json. A source whose decision is NO_GO or HOLD is refused here, before any file is
copied; the `test` rows of the assignments are dropped (the test split stays closed to exploration) and counted. Images
longer than --max-side are shrunk to a JPEG (labels are normalised, so they stay valid; a .png becomes a .jpg and the
assignment and group keys follow). The bundle is then built and self-verified by assemble_yolo.py, zipped
deterministically, and colab_receipt.draft_exploratory writes the receipt draft with every gate still PENDING.
Exploration is not the qualification: its valid split is external and optimistic, and its weights are AGPL and, with
MVTec data, non-commercial. Needs Pillow only when an image has to be shrunk.
"""

from __future__ import annotations

import argparse
import csv
import json
import shutil
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import assemble_yolo as ay  # noqa: E402
import colab_receipt as cr  # noqa: E402
import merge_sources as ms  # noqa: E402


class ExploratoryError(ValueError):
    """The requested exploratory bundle is not admissible."""


def shrink(source: Path, target: Path, max_side: int) -> Path:
    """Copy an image, shrinking it to a JPEG when its longer side exceeds max_side; returns the written path."""
    width, height = ms.image_size(source)
    if max(width, height) <= max_side:
        shutil.copyfile(source, target)
        return target
    from PIL import Image  # noqa: PLC0415

    target = target.with_suffix(".jpg")
    with Image.open(source) as image:
        scale = max_side / max(width, height)
        image.convert("RGB").resize((round(width * scale), round(height * scale)), Image.Resampling.LANCZOS).save(
            target, quality=92
        )
    return target


def read_rows(path: Path) -> list[dict]:
    with path.open(encoding="utf-8-sig", newline="") as handle:
        return list(csv.DictReader(handle))


def build(sources: dict[str, Path], assignments: list[dict], groups: list[dict], out: Path, template: dict,
          aliases: dict[str, str] | None = None, max_side: int = 960) -> dict:  # fmt: skip
    registry = ms.load_sources()
    for key in sources:
        status = registry.get(key, {}).get("decision", {}).get("status")
        if status not in cr.ADMISSIBLE:
            raise ExploratoryError(f"source {key!r} is not admissible for exploration (decision: {status})")
    if out.exists() and any(out.iterdir()):
        raise FileExistsError(f"output folder is not empty: {out}")

    def rekey(name: str) -> str:
        head, _, rest = name.partition("/")
        return f"{(aliases or {}).get(head, head)}/{rest}"

    kept, dropped_test = {}, 0
    for row in assignments:
        key = rekey(row["image"])
        if row["split"] == "test":
            dropped_test += 1
        elif key.partition("/")[0] in sources:
            kept[key] = row["split"]
    staging, renamed = out / "staging", {}
    for key, root in sources.items():
        (staging / key / "images").mkdir(parents=True)
        (staging / key / "labels").mkdir()
        for old in sorted(k for k in kept if k.startswith(key + "/")):
            name = old.partition("/")[2]
            written = shrink(root / "images" / name, staging / key / "images" / name, max_side)
            label = root / "labels" / (Path(name).stem + ".txt")
            shutil.copyfile(label, staging / key / "labels" / (written.stem + ".txt"))
            renamed[old] = f"{key}/{written.name}"
    final = {renamed[k]: split for k, split in kept.items()}
    group_of = {renamed[rekey(r["image"])]: r["group_id"] for r in groups if rekey(r["image"]) in renamed}
    bundle = out / "bundle"
    result = ay.assemble({k: staging / k for k in sources}, final, bundle, groups=group_of)
    archive = out / "bundle.zip"
    digest = ay.make_zip(bundle, archive)
    assignments_file = out / "assignments_exploratory.csv"
    with assignments_file.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(["image", "split"])
        writer.writerows(sorted(final.items()))
    receipt = cr.draft_exploratory(archive, assignments_file, template, registry)
    (out / "qualification.draft.json").write_text(json.dumps(receipt, indent=1) + "\n", encoding="utf-8")
    summary = {
        "images": result["images"], "per_source": result["per_source"], "boxes_per_class": result["boxes_per_class"],
        "test_rows_dropped": dropped_test, "zip_sha256": digest, "max_side": max_side,
    }  # fmt: skip
    (out / "exploratory_summary.json").write_text(json.dumps(summary, indent=1), encoding="utf-8")
    return summary


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--source", action="append", required=True, metavar="KEY=DIR")
    parser.add_argument("--assignments", type=Path, required=True)
    parser.add_argument("--groups", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--template", type=Path, required=True)
    parser.add_argument("--alias", action="append", default=[], metavar="SHORT=KEY")
    parser.add_argument("--max-side", type=int, default=960)
    args = parser.parse_args()
    try:
        sources = {k: Path(d) for k, _, d in (s.partition("=") for s in args.source)}
        aliases = {a: k for a, _, k in (x.partition("=") for x in args.alias)}
        template = json.loads(args.template.read_text(encoding="utf-8"))
        summary = build(sources, read_rows(args.assignments), read_rows(args.groups), args.out, template, aliases,
                        args.max_side)  # fmt: skip
    except (ExploratoryError, ay.AssembleError, OSError, ValueError, KeyError) as error:
        print(f"refused: {error}", file=sys.stderr)
        return 2
    print(json.dumps(summary, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
