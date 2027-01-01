"""Render read-only side-by-side sheets for cross-split near-duplicate candidates."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

CARD = (760, 280)
IMAGE = (350, 238)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset-root", type=Path, required=True)
    parser.add_argument("--audit-report", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args()
    root = args.dataset_root.resolve(strict=True)
    report = json.loads(args.audit_report.read_text(encoding="utf-8"))
    pairs = report["duplicates"]["near_cross_split_candidates_dhash_hamming_le_4"]
    output = args.output_dir.resolve()
    output.mkdir(parents=True, exist_ok=False)
    font = ImageFont.load_default()
    for sheet_number, offset in enumerate(range(0, len(pairs), 8), 1):
        batch = pairs[offset : offset + 8]
        sheet = Image.new("RGB", (CARD[0] * 2, CARD[1] * 4), (245, 245, 245))
        draw = ImageDraw.Draw(sheet)
        for index, pair in enumerate(batch):
            x0, y0 = (index % 2) * CARD[0], (index // 2) * CARD[1]
            draw.text(
                (x0 + 8, y0 + 3),
                f"Candidate {offset + index + 1} | dHash distance {pair['dhash_distance']}",
                fill=(0, 0, 0),
                font=font,
            )
            for side, key in enumerate(("left", "right")):
                relative = pair[key]
                image_path = root / relative
                with Image.open(image_path) as image:
                    image = image.convert("RGB")
                    image.thumbnail(IMAGE)
                    ix = x0 + side * (CARD[0] // 2) + (CARD[0] // 2 - image.width) // 2
                    iy = y0 + 22 + (IMAGE[1] - image.height) // 2
                    sheet.paste(image, (ix, iy))
                label = f"{key}: {Path(relative).parent.parent.name} / {Path(relative).name[:42]}"
                draw.text((x0 + side * (CARD[0] // 2) + 8, y0 + 262), label, fill=(10, 10, 10), font=font)
        sheet.save(output / f"near-duplicates-{sheet_number:02d}.jpg", quality=90, optimize=True)
    print(
        json.dumps(
            {
                "candidate_pairs": len(pairs),
                "contact_sheets": (len(pairs) + 7) // 8,
                "directory": str(output),
            }
        )
    )


if __name__ == "__main__":
    main()
