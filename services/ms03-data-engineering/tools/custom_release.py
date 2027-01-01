"""Validate and stage a custom PNG dataset in an isolated local release."""

import argparse
import hashlib
import io
import json
import re
from pathlib import Path
from tempfile import TemporaryDirectory

import pandas as pd
import pandera.pandas as pa
from PIL import Image

CODE = re.compile(r"[a-z0-9][a-z0-9_-]{0,39}")
RELATIVE = re.compile(r"(train|validation|evaluation)/([a-z0-9][a-z0-9_-]{0,39})/([A-Za-z0-9_-]+\.png)")
MAX_BYTES = 8 * 1024 * 1024
SCHEMA = pa.DataFrameSchema({
    "path": pa.Column(str, unique=True),
    "split": pa.Column(str, pa.Check.isin(["train", "validation", "evaluation"])),
    "label": pa.Column(str, pa.Check.str_matches(r"^[a-z0-9][a-z0-9_-]{0,39}$")),
    "sha256": pa.Column(str, pa.Check.str_matches(r"^[0-9a-f]{64}$"), unique=True),
    "pixel_sha256": pa.Column(str, pa.Check.str_matches(r"^[0-9a-f]{64}$"), unique=True),
    "width": pa.Column(int, pa.Check.in_range(1, 4096)),
    "height": pa.Column(int, pa.Check.in_range(1, 4096)),
    "mode": pa.Column(str, pa.Check.isin(["RGB", "L"])),
}, strict=True)


def stable(value):
    return (json.dumps(value, sort_keys=True, allow_nan=False, indent=2) + "\n").encode()


def inspect(data):
    digest = hashlib.sha256(data).hexdigest()
    with Image.open(io.BytesIO(data), formats=("PNG",)) as image:
        width, height = image.size
        if max(width, height) > 4096 or width * height > 4_194_304:
            raise ValueError("Image dimensions exceed the release limit")
        if image.mode not in {"RGB", "L"} or getattr(image, "n_frames", 1) != 1:
            raise ValueError("Expected a single-frame RGB or grayscale PNG")
        pixels = image.convert("RGB").tobytes()
        pixel_digest = hashlib.sha256(f"{width}x{height}\0".encode() + pixels).hexdigest()
        return {"sha256": digest, "pixel_sha256": pixel_digest, "width": width, "height": height, "mode": image.mode}


def custom_paths(root):
    for split in sorted(root.iterdir()):
        if split.name not in {"train", "validation", "evaluation"} or split.is_symlink() or not split.is_dir():
            raise ValueError("Unexpected split or link")
        for label in sorted(split.iterdir()):
            if label.is_symlink() or not label.is_dir():
                raise ValueError("Unexpected label or link")
            for file in sorted(label.iterdir()):
                yield file, file.relative_to(root).as_posix()


def mvtec_paths(root):
    train = root / "train" / "good"
    test = root / "test"
    if any(path.is_symlink() or not path.is_dir() for path in (root / "train", train, test)):
        raise ValueError("Expected the native MVTec train/good and test directories")
    normals = sorted(train.iterdir(), key=lambda file: hashlib.sha256(file.name.encode()).hexdigest())
    split = max(1, len(normals) // 5)
    for index, file in enumerate(normals):
        yield file, f"{'validation' if index < split else 'train'}/normal/{file.name}"
    for label in sorted(test.iterdir()):
        if label.is_symlink() or not label.is_dir():
            raise ValueError("Unexpected MVTec test category")
        for file in sorted(label.iterdir()):
            yield file, f"evaluation/{'normal' if label.name == 'good' else label.name}/{file.name}"


def files(root, origin):
    for file, relative in (mvtec_paths(root) if origin == "mvtec_ad" else custom_paths(root)):
        match = RELATIVE.fullmatch(relative)
        if (match is None or file.is_symlink() or not file.is_file()
                or not file.resolve(strict=True).is_relative_to(root)):
            raise ValueError("Unexpected image path or link")
        with file.open("rb") as source:
            raw = source.read(MAX_BYTES + 1)
        if len(raw) > MAX_BYTES:
            raise ValueError("Image size exceeds the release limit")
        yield {"path": relative, "split": match[1], "label": match[2], **inspect(raw)}, raw


def stage(source, output, *, product, origin, license_id, blocked):
    root = source.resolve(strict=True)
    output = output.resolve(strict=True)
    if not CODE.fullmatch(product) or product in {"unknown", "auto"} or not license_id.strip():
        raise ValueError("Invalid product or missing license")
    if source.is_symlink() or not blocked or output.is_relative_to(root) or root.is_relative_to(output):
        raise ValueError("Use disjoint trusted input/output roots and the L08 exclusion file")
    with TemporaryDirectory(prefix=".import-", dir=output) as temporary:
        pending = Path(temporary) / "release"
        (pending / "data").mkdir(parents=True)
        rows = []
        total_bytes = 0
        for row, raw in files(root, origin):
            total_bytes += len(raw)
            if len(rows) >= 5000 or {row["sha256"], row["pixel_sha256"]} & blocked:
                raise ValueError("Release limit or held-out exclusion exceeded")
            if total_bytes > 2 * 1024**3:
                raise ValueError("Release exceeds the byte budget")
            if row["split"] != "evaluation" and row["label"] != "normal":
                raise ValueError("Training and calibration require normal images")
            target = pending / "data" / row["path"]
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(raw)
            rows.append(row)
        SCHEMA.validate(pd.DataFrame(rows), lazy=True)
        counts = {(row["split"], row["label"]) for row in rows}
        if (not {("train", "normal"), ("validation", "normal"), ("evaluation", "normal")} <= counts
                or not any(split == "evaluation" and label != "normal" for split, label in counts)):
            raise ValueError("Missing train, validation or labelled evaluation partition")
        manifest = {"schema": 1, "product": product, "origin": origin, "license": license_id, "images": rows}
        data = stable(manifest)
        release = output / hashlib.sha256(data).hexdigest()
        (pending / "manifest.json").write_bytes(data)
        if release.exists():
            if release.is_symlink() or (release / "manifest.json").read_bytes() != data:
                raise ValueError("Existing release differs")
            for row in rows:
                file = release / "data" / row["path"]
                if (not file.resolve(strict=True).is_relative_to(release)
                        or hashlib.sha256(file.read_bytes()).hexdigest() != row["sha256"]):
                    raise ValueError("Existing release data differs")
        else:
            pending.rename(release)
    return release


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("source", type=Path)
    p.add_argument("output", type=Path)
    p.add_argument("--product", required=True)
    p.add_argument("--origin", choices=("custom", "mvtec_ad", "synthetic"), required=True)
    p.add_argument("--license", required=True)
    p.add_argument("--exclusions", type=Path, required=True)
    args = p.parse_args()
    blocked = set(args.exclusions.read_text(encoding="ascii").splitlines())
    if not blocked or any(not re.fullmatch(r"[a-f0-9]{64}", digest) for digest in blocked):
        raise ValueError("Invalid L08 exclusion file")
    print(stage(args.source, args.output, product=args.product, origin=args.origin,
                license_id=args.license, blocked=blocked).name)


if __name__ == "__main__":
    main()
