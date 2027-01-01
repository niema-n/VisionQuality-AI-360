"""Render read-only contact sheets for empty YOLO label files."""

from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

CELL = (480, 340)
PAGE = (CELL[0] * 4, CELL[1] * 4)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset-root", type=Path, required=True)
    parser.add_argument("--review-csv", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args()
    root = args.dataset_root.resolve(strict=True)
    output = args.output_dir.resolve()
    output.mkdir(parents=True, exist_ok=False)
    with args.review_csv.open(encoding="utf-8-sig", newline="") as stream:
        rows = list(csv.DictReader(stream))
    font = ImageFont.load_default()
    for page_no, offset in enumerate(range(0, len(rows), 16), 1):
        sheet = Image.new("RGB", PAGE, (245, 245, 245))
        draw = ImageDraw.Draw(sheet)
        for index, row in enumerate(rows[offset : offset + 16]):
            x0, y0 = index % 4 * CELL[0], index // 4 * CELL[1]
            relative = row["image"]
            with Image.open(root / relative) as source:
                image = source.convert("RGB")
                image.thumbnail((CELL[0] - 12, CELL[1] - 48))
                x = x0 + (CELL[0] - image.width) // 2
                y = y0 + 4
                sheet.paste(image, (x, y))
            draw.rectangle((x0, y0, x0 + CELL[0] - 1, y0 + CELL[1] - 1), outline=(130, 130, 130), width=2)
            draw.text((x0 + 6, y0 + CELL[1] - 38), f"{offset + index + 1:02d} | {relative}", fill=(0, 0, 0), font=font)
        sheet.save(output / f"empty-labels-{page_no:02d}.jpg", quality=90, optimize=True)
    print(json.dumps({"empty_labels": len(rows), "contact_sheets": (len(rows) + 15) // 16, "directory": str(output)}))


if __name__ == "__main__":
    main()
