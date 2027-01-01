"""Assemble a YOLO training bundle from harmonised sources and an assignments file, with a hash manifest.

  assemble_yolo.py --source webcam=DIR --source mvtec=DIR --assignments assignments.csv --out bundle [--zip]
Each DIR holds `images/` and `labels/` side by side (YOLO, four classes). Assignment keys are `<source>/<file>`
(or just `<file>` with a single source) and splits are train, valid, test. The bundle contains
  <split>/images, <split>/labels, data.yaml, dataset_manifest.json (source of every image, boxes per class and
  split, per-source counts) and bundle_manifest.json (path, size, SHA-256 of every file, as the Colab notebook checks).
Policy flags: --require-webcam-eval refuses a bundle whose valid or test split contains an image that is not from the
source named `webcam`, and --forbid-source NAME refuses any image of a source (for example non-commercial data).
Images are hard-linked into the bundle unless --zip or --copy is given. Nothing is uploaded or trained.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import shutil
import sys
import zipfile
from collections import Counter, defaultdict
from pathlib import Path

SPLITS = ("train", "valid", "test")
CLASSES = ["Bolt", "Nut", "Screw", "Washer"]
FIXED_TIME = (2026, 1, 1, 0, 0, 0)


class AssembleError(ValueError):
    """The bundle would break a data policy or is incomplete."""


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def read_assignments(path: Path) -> dict[str, str]:
    with path.open(encoding="utf-8-sig", newline="") as handle:
        rows = list(csv.DictReader(handle))
    out = {}
    for row in rows:
        if row["split"] not in SPLITS:
            raise AssembleError(f"split must be one of {SPLITS}: {row}")
        if row["image"] in out:
            raise AssembleError(f"image assigned twice: {row['image']}")
        out[row["image"]] = row["split"]
    return out


def place(source: Path, target: Path, copy: bool) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    if copy:
        shutil.copyfile(source, target)
        return
    try:
        os.link(source, target)
    except OSError:
        shutil.copyfile(source, target)


def read_quarantine(path: Path) -> set[str]:
    """Image names of a quarantine.csv (column `image`)."""
    with path.open(encoding="utf-8-sig", newline="") as handle:
        return {row["image"] for row in csv.DictReader(handle)}


def quarantine_hashes(sources: dict[str, Path], quarantined: dict[str, set[str]]) -> set[str]:
    """SHA-256 of every quarantined source image, so a renamed copy is still recognised by its content.

    The file is looked up in the source's own images/ folder, then in quarantine/images beside it or inside it (where
    harmonize_mvtec.py keeps quarantined images). A listed image found in neither is an error: a hash that cannot be
    computed would silently weaken the guarantee."""
    hashes = set()
    for name, names in quarantined.items():
        if name not in sources:
            continue
        for image in names:
            for folder in (sources[name] / "images", sources[name] / "quarantine" / "images",
                           sources[name].parent / "quarantine" / "images"):  # fmt: skip
                if (folder / image).is_file():
                    hashes.add(sha256(folder / image))
                    break
            else:
                raise AssembleError(f"quarantined image {name}/{image} was not found, its content cannot be excluded")
    return hashes


def label_problem(text: str) -> str | None:
    for number, line in enumerate(text.splitlines(), 1):
        if not line.strip():
            continue
        parts = line.split()
        try:
            ok = len(parts) == 5 and parts[0] in {"0", "1", "2", "3"} and all(0 <= float(v) <= 1 for v in parts[1:])
        except ValueError:
            ok = False
        if not ok:
            return f"line {number} is not a class 0-3 and four values in [0, 1]"
    return None


def verify_bundle(out: Path, quarantined: dict[str, set[str]] | None = None,
                  quarantined_sha256: set[str] | None = None) -> dict:  # fmt: skip
    """Re-read a finished bundle and prove the properties training depends on; raises AssembleError otherwise.

    - the files on disk are exactly the files listed in bundle_manifest.json (no undeclared, missing or altered file)
    - every image and label matches the digest recorded by the builder in dataset_manifest.json, and every label line
      is a class 0 to 3 with four values in [0, 1], so an edited annotation is caught even if the listing was rewritten
    - no image name or content hash appears in two splits
    - no quarantined image is present, by source name or by content (a renamed copy has the same SHA-256)
    - data.yaml sends train, val and test to three separate folders"""
    manifest = json.loads((out / "dataset_manifest.json").read_text(encoding="utf-8"))
    listing = json.loads((out / "bundle_manifest.json").read_text(encoding="utf-8"))["files"]
    problems, seen_hash, seen_name = [], {}, {}
    on_disk = {p.relative_to(out).as_posix() for p in out.rglob("*") if p.is_file()} - {"bundle_manifest.json"}
    listed = {item["path"] for item in listing}
    problems += [f"undeclared file: {name}" for name in sorted(on_disk - listed)]
    problems += [f"listed but missing: {name}" for name in sorted(listed - on_disk)]
    for item in listing:
        path = out / item["path"]
        if path.is_file() and (path.stat().st_size != item["size"] or sha256(path) != item["sha256"]):
            problems.append(f"altered file: {item['path']}")
    declared = {item["bundle_path"] for item in manifest["images"]} | {
        f"{item['split']}/labels/{Path(item['bundle_path']).stem}.txt" for item in manifest["images"]
    }
    declared |= {"data.yaml", "dataset_manifest.json", "groups.csv"}
    problems += [f"file not in dataset_manifest.json: {name}" for name in sorted(on_disk - declared) if name in listed]
    banned_hashes = set(manifest.get("quarantined_sha256", [])) | set(quarantined_sha256 or ())
    for item in manifest["images"]:
        path = out / item["bundle_path"]
        label = out / item["split"] / "labels" / (path.stem + ".txt")
        if not path.is_file() or sha256(path) != item["sha256"]:
            problems.append(f"missing or altered: {item['bundle_path']}")
            continue
        if not label.is_file():
            problems.append(f"no label: {item['bundle_path']}")
        else:
            if item.get("label_sha256") and sha256(label) != item["label_sha256"]:
                problems.append(f"annotation altered: {label.relative_to(out).as_posix()}")
            bad = label_problem(label.read_text(encoding="utf-8"))
            if bad:
                problems.append(f"invalid annotation {label.relative_to(out).as_posix()}: {bad}")
        for table, key in ((seen_hash, item["sha256"]), (seen_name, item["image"])):
            if key in table and table[key] != item["split"]:
                problems.append(f"{item['image']} appears in {table[key]} and {item['split']}")
            table[key] = item["split"]
        if item["image"].rsplit("/", 1)[-1] in (quarantined or {}).get(item["source"], set()):
            problems.append(f"quarantined image in the bundle: {item['image']}")
        elif item["sha256"] in banned_hashes:
            problems.append(f"quarantined image in the bundle under another name: {item['image']}")
    yaml_text = (out / "data.yaml").read_text(encoding="utf-8")
    wanted = {"train": "train/images", "val": "valid/images", "test": "test/images"}
    pairs = (line.partition(":") for line in yaml_text.splitlines())
    found = {k.strip(): v.strip() for k, _, v in pairs if k.strip() in wanted}
    if found != wanted:
        problems.append(f"data.yaml must send train, val and test to separate folders, found {found}")
    if problems:
        raise AssembleError(f"{len(problems)} bundle problems, for example {problems[:3]}")
    return {"images": len(manifest["images"]), "files": len(listing), "verified": True}


def assemble(sources: dict[str, Path], assignments: dict[str, str], out: Path, *, require_webcam_eval=False,
             forbid: tuple[str, ...] = (), copy: bool = False, groups: dict[str, str] | None = None,
             quarantined: dict[str, set[str]] | None = None) -> dict:  # fmt: skip  # noqa: E501
    if out.exists() and any(out.iterdir()):
        raise AssembleError(f"output folder is not empty: {out}")
    keyed = {}
    for name, root in sources.items():
        for image in sorted((root / "images").iterdir()):
            key = f"{name}/{image.name}" if len(sources) > 1 else image.name
            keyed[key] = (name, image, root / "labels" / (image.stem + ".txt"))
    unknown = sorted(set(assignments) - set(keyed))
    if unknown:
        raise AssembleError(f"assignments name images that do not exist: {unknown[:3]}")
    chosen = {k: v for k, v in keyed.items() if k in assignments}
    banned_hashes = quarantine_hashes(sources, quarantined or {})
    blocked = sorted(k for k, v in chosen.items()
                     if v[1].name in (quarantined or {}).get(v[0], set()) or sha256(v[1]) in banned_hashes)  # fmt: skip
    if blocked:
        raise AssembleError(f"{len(blocked)} assigned images are quarantined (by name or content): {blocked[:3]}")
    banned = sorted({v[0] for v in chosen.values()} & set(forbid))
    if banned:
        raise AssembleError(f"source(s) {banned} are forbidden in this bundle")
    if require_webcam_eval:
        bad = sorted(k for k, v in chosen.items() if assignments[k] in ("valid", "test") and v[0] != "webcam")
        if bad:
            raise AssembleError(f"{len(bad)} non-webcam images in valid or test, for example {bad[:3]}")
    manifest = {"images": [], "boxes_per_class": {s: {c: 0 for c in CLASSES} for s in SPLITS},
                "per_source": defaultdict(Counter)}  # fmt: skip
    for key, (name, image, label) in sorted(chosen.items()):
        if not label.is_file():
            raise AssembleError(f"no label file for {key}")
        split = assignments[key]
        stem = key.replace("/", "__").rsplit(".", 1)[0]
        place(image, out / split / "images" / (stem + image.suffix), copy)
        place(label, out / split / "labels" / (stem + ".txt"), True)
        for line in label.read_text(encoding="utf-8").splitlines():
            if line.strip():
                manifest["boxes_per_class"][split][CLASSES[int(line.split()[0])]] += 1
        manifest["per_source"][name][split] += 1
        manifest["images"].append({"image": key, "source": name, "split": split, "sha256": sha256(image),
                                   "label_sha256": sha256(label)})  # fmt: skip
        manifest["images"][-1]["bundle_path"] = f"{split}/images/{stem}{image.suffix}"
    manifest["per_source"] = {k: dict(v) for k, v in manifest["per_source"].items()}
    manifest["quarantined_sha256"] = sorted(banned_hashes)
    if groups is not None:
        missing = sorted(k for k in chosen if k not in groups)
        if missing:
            raise AssembleError(f"{len(missing)} images have no group, for example {missing[:3]}")
        with (out / "groups.csv").open("w", encoding="utf-8", newline="") as handle:
            writer = csv.writer(handle)
            writer.writerow(["image", "source", "split", "group_id"])
            for item in manifest["images"]:
                writer.writerow([item["bundle_path"], item["source"], item["split"], groups[item["image"]]])
    (out / "data.yaml").write_text(
        f"path: .\ntrain: train/images\nval: valid/images\ntest: test/images\n\nnc: 4\nnames: {CLASSES}\n",
        encoding="utf-8",
    )
    (out / "dataset_manifest.json").write_text(json.dumps(manifest, indent=1), encoding="utf-8")
    files = [p for p in sorted(out.rglob("*")) if p.is_file() and p.name != "bundle_manifest.json"]
    listing = [{"path": p.relative_to(out).as_posix(), "size": p.stat().st_size, "sha256": sha256(p)} for p in files]
    (out / "bundle_manifest.json").write_text(json.dumps({"files": listing}, indent=1), encoding="utf-8")
    verify_bundle(out, quarantined, banned_hashes)
    return {"images": len(chosen), "per_source": manifest["per_source"], "boxes_per_class": manifest["boxes_per_class"]}


def read_groups(path: Path | None) -> dict[str, str] | None:
    if path is None:
        return None
    with path.open(encoding="utf-8-sig", newline="") as handle:
        return {r["image"]: r["group_id"] for r in csv.DictReader(handle)}


def make_zip(folder: Path, target: Path) -> str:
    """Deterministic archive (sorted entries, fixed timestamps), so the same bundle always has the same SHA-256."""
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as archive:
        for path in sorted(p for p in folder.rglob("*") if p.is_file()):
            info = zipfile.ZipInfo(path.relative_to(folder).as_posix(), FIXED_TIME)
            info.compress_type = zipfile.ZIP_DEFLATED
            archive.writestr(info, path.read_bytes())
    digest = sha256(target)
    target.with_name(target.name + ".sha256").write_text(f"{digest}  {target.name}\n", encoding="utf-8")
    return digest


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--source", action="append", default=[], metavar="NAME=DIR")
    parser.add_argument("--assignments", type=Path)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--verify", type=Path, metavar="BUNDLE_DIR",
                        help="only re-verify a finished bundle folder (use --quarantine to add exclusions)")
    parser.add_argument("--require-webcam-eval", action="store_true")
    parser.add_argument("--forbid-source", action="append", default=[])
    parser.add_argument("--groups", type=Path, help="CSV image,group_id (keys as in the assignments) for groups.csv")
    parser.add_argument("--quarantine", action="append", default=[], metavar="NAME=quarantine.csv",
                        help="images of that source that must never enter the bundle")
    parser.add_argument("--copy", action="store_true")
    parser.add_argument("--zip", action="store_true")
    args = parser.parse_args()
    if not args.verify and not (args.source and args.assignments and args.out):
        parser.error("--source, --assignments and --out are required to build a bundle")
    try:
        if args.verify:
            names = {n: read_quarantine(Path(c)) for n, _, c in (q.partition("=") for q in args.quarantine)}
            print(json.dumps(verify_bundle(args.verify, names)))
            return 0
        sources = {n: Path(d) for n, _, d in (s.partition("=") for s in args.source)}
        quarantined = {n: read_quarantine(Path(c)) for n, _, c in (q.partition("=") for q in args.quarantine)}
        result = assemble(sources, read_assignments(args.assignments), args.out, quarantined=quarantined,
                          require_webcam_eval=args.require_webcam_eval, forbid=tuple(args.forbid_source), copy=args.copy, groups=read_groups(args.groups))  # fmt: skip  # noqa: E501
        if args.zip:
            result["zip_sha256"] = make_zip(args.out, args.out.with_suffix(".zip"))
    except (AssembleError, OSError, KeyError, ValueError) as error:
        print(f"refused: {error}", file=sys.stderr)
        return 2
    print(json.dumps(result, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
