"""Plan, validate and group the independent webcam capture set (the data every real-world claim rests on).

Offline, standard library only (Pillow is not needed: image size comes from the file header).
  template   write capture_manifest.template.csv with every field a capture must record
  plan       assign physical parts and capture sessions to train / valid / test BEFORE any capture, so that a part or a
             session can never straddle splits; writes capture_plan.csv
  plan --pilot  a separate plan of 10 physical parts per class (PILOT-<CLASS>-NN, sessions PILOT-Sxx, split "pilot")
             to rehearse the whole chain; its parts never enter the final plan or any bundle (see pilot-exclude)
  pilot-kit  from the pilot plan, write the printable part sheet (csv and markdown), a capture log with the time
             fields, one capture folder per session and the exact commands for each session
  pilot-report  the pilot's exit criteria from the plan, the session manifests and the capture log
  pilot-exclude  write quarantine.csv with every image of a pilot part or session, for assemble_yolo --quarantine
  init       pre-fill a manifest for one session folder: SHA-256, resolution, UTC time from the file date, bursts
             (shots less than --burst-gap seconds apart), session constants; part_id and scene_type are left for the
             operator and block validation until filled
  validate   check a filled manifest against the image folder: files, SHA-256, resolution, required fields, scene mix
  groups     write provenance.csv (image, source_group): images that share a physical part, a burst or a capture
             session fall in one group. Feed it to `dedup_group_split.py analyze --provenance` and then `assign`
             so that a part, burst or session never crosses train / valid / test.
Nothing here uploads, trains or deletes anything.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import struct
import sys
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path

FIELDS = [
    "image",
    "sha256",
    "part_id",
    "burst_id",
    "session_id",
    "lot_id",
    "capture_utc",
    "operator",
    "camera_id",
    "resolution",
    "exposure_ms",
    "white_balance_k",
    "focus_locked",
    "lighting",
    "background",
    "scale_target_outside_boxes",
    "scene_type",
    "classes_present",
    "consent_ref",
    "notes",
]
REQUIRED = [f for f in FIELDS if f not in {"part_id", "burst_id", "notes", "classes_present"}]
SCENES = {"single", "multi", "clutter", "occlusion", "empty"}
MIN_SIDE = 720
MIN_EMPTY_SHARE = 0.10
MIN_MULTI_SHARE = 0.40


class ManifestError(ValueError):
    """The manifest cannot be used as given."""


def image_size(path: Path) -> tuple[int, int]:
    data = path.read_bytes()
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return struct.unpack(">II", data[16:24])
    if data[:2] == b"\xff\xd8":
        position = 2
        while position + 9 < len(data):
            if data[position] != 0xFF:
                position += 1
                continue
            marker = data[position + 1]
            if 0xC0 <= marker <= 0xCF and marker not in (0xC4, 0xC8, 0xCC):
                return (
                    int.from_bytes(data[position + 7 : position + 9], "big"),
                    int.from_bytes(data[position + 5 : position + 7], "big"),
                )
            position += 2 + int.from_bytes(data[position + 2 : position + 4], "big")
    raise ManifestError(f"unsupported or truncated image: {path}")


def init_manifest(images: Path, constants: dict, burst_gap: float = 5.0) -> list[dict]:
    """One row per image of a session folder; per-image facts are measured, never typed."""
    files = sorted((p for p in images.iterdir() if p.suffix.lower() in {".png", ".jpg", ".jpeg"}),
                   key=lambda p: (p.stat().st_mtime, p.name))  # fmt: skip
    rows, burst, previous = [], 0, None
    for path in files:
        taken = path.stat().st_mtime
        if previous is None or taken - previous > burst_gap:
            burst += 1
        previous = taken
        width, height = image_size(path)
        rows.append({field: "" for field in FIELDS} | {
            "image": path.name, "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
            "burst_id": f"{constants['session_id']}-b{burst:03d}", "resolution": f"{width}x{height}",
            "capture_utc": datetime.fromtimestamp(taken, UTC).strftime("%Y-%m-%dT%H:%M:%SZ"), **constants,
        })  # fmt: skip
    return rows


CLASSES = ["Bolt", "Nut", "Screw", "Washer"]


def make_plan(
    parts_per_class: int, ratios: tuple[float, float, float], parts_per_session: int, seed: int
) -> list[dict]:
    """Part-level split, then sessions that each contain parts of one split only."""
    import random  # noqa: PLC0415

    if abs(sum(ratios) - 1) > 1e-6 or min(ratios) <= 0:
        raise ManifestError("ratios must be positive and sum to 1")
    counts = [round(parts_per_class * r) for r in ratios]
    counts[0] += parts_per_class - sum(counts)
    if min(counts) < 1:
        raise ManifestError("too few parts per class for three splits")
    rng = random.Random(seed)
    plan, splits = [], ("train", "valid", "test")
    for split, count in zip(splits, counts, strict=True):
        parts = [
            (c, f"{c.upper()}-{i + 1:03d}")
            for c in CLASSES
            for i in range(sum(counts[: splits.index(split)]), sum(counts[: splits.index(split)]) + count)
        ]  # noqa: E501
        rng.shuffle(parts)
        for index, (cls, part) in enumerate(parts):
            plan.append({"part_id": part, "class": cls, "planned_split": split,
                         "session_id": f"{split[:2].upper()}-S{index // parts_per_session + 1:02d}"})  # fmt: skip
    return plan


PILOT_PREFIX = "PILOT-"
NON_CAPTURE_PREFIXES = (PILOT_PREFIX, "SIM-", "TECH-")  # pilot rehearsal, simulation pack, technical pilot


def is_pilot(row: dict) -> bool:
    return any((row.get(key) or "").strip().startswith(NON_CAPTURE_PREFIXES) for key in ("part_id", "session_id"))


def make_pilot_plan(parts_per_class: int = 10, parts_per_session: int = 12, seed: int = 42) -> list[dict]:
    """The pilot rehearsal: whole parts and sessions that exist in no other plan (split `pilot`)."""
    import random  # noqa: PLC0415

    if parts_per_class < 1:
        raise ManifestError("a pilot needs at least one part per class")
    parts = [(c, f"{PILOT_PREFIX}{c.upper()}-{i + 1:02d}") for c in CLASSES for i in range(parts_per_class)]
    random.Random(seed).shuffle(parts)
    return [{"part_id": part, "class": cls, "planned_split": "pilot",
             "session_id": f"{PILOT_PREFIX}S{index // parts_per_session + 1:02d}"}
            for index, (cls, part) in enumerate(parts)]  # fmt: skip


def pilot_exclusions(rows: list[dict]) -> list[dict]:
    """Images that must never reach a training bundle because they belong to the pilot."""
    return [{"image": r["image"], "unresolved_boxes": "pilot"} for r in rows if is_pilot(r)]


def pilot_coverage(rows: list[dict], plan: list[dict]) -> dict:
    """Planned pilot parts that have no image yet, per class."""
    captured = {(r.get("part_id") or "").strip() for r in rows}
    missing = [p for p in plan if p["part_id"] not in captured]
    return {"planned": len(plan), "captured": len(plan) - len(missing),
            "missing_per_class": dict(Counter(p["class"] for p in missing))}  # fmt: skip


PART_SHEET = ["part_id", "class", "session_id", "type_and_size", "finish", "head_or_drive", "captured", "notes"]
LOG_FIELDS = ["part_id", "session_id", "capture_minutes", "annotator1_minutes", "annotator2_minutes", "disputed",
              "issues"]  # fmt: skip


def pilot_kit(plan: list[dict], out: Path, manifests_hint: str = "manifests") -> dict:
    """Write the part sheet, the capture log template, the session folders and the commands for each session."""
    if any(p["planned_split"] != "pilot" for p in plan):
        raise ManifestError("pilot-kit needs a pilot plan (planned_split = pilot)")
    if out.exists() and any(out.iterdir()):
        raise FileExistsError(f"output folder is not empty: {out}")
    sessions: dict[str, list[dict]] = {}
    for part in plan:
        sessions.setdefault(part["session_id"], []).append(part)
    out.mkdir(parents=True, exist_ok=True)
    with (out / "part_sheet.csv").open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=PART_SHEET)
        writer.writeheader()
        writer.writerows({"part_id": p["part_id"], "class": p["class"], "session_id": p["session_id"], "captured": "no"}
                         for p in plan)  # fmt: skip
    with (out / "capture_log.csv").open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=LOG_FIELDS)
        writer.writeheader()
        writer.writerows({"part_id": p["part_id"], "session_id": p["session_id"]} for p in plan)
    lines = ["# Pilot part sheet: write each ID on the part's bag or tray, tick when captured", ""]
    commands = []
    for session, parts in sorted(sessions.items()):
        (out / "captures" / session).mkdir(parents=True)
        lines += [f"## {session}", "", "| done | part_id | class | type and size | finish | head or drive |",
                  "|---|---|---|---|---|---|"]  # fmt: skip
        lines += [f"| [ ] | {p['part_id']} | {p['class']} | | | |" for p in sorted(parts, key=lambda p: p["part_id"])]
        lines.append("")
        commands += [
            f"# {session}",
            f"python services/ms02-computer-vision/tools/webcam_collection.py init --images captures/{session} "
            f"--out {manifests_hint}/{session}.csv --session-id {session} --lot-id PILOT --operator <initials> "
            f'--camera-id <camera> --lighting "diffuse 5000K" --background "matte grey" --consent-ref <ref> '
            "--exposure-ms 10 --white-balance-k 5000",
            "python services/ms02-computer-vision/tools/webcam_collection.py validate "
            f"--manifest {manifests_hint}/{session}.csv --images captures/{session} --plan pilot_plan.csv",
            "python services/ms02-computer-vision/tools/cvat_webcam_setup.py --pilot --password-file <file> "
            f"--images captures/{session} --manifest {manifests_hint}/{session}.csv --task PILOT-{session}",
            "",
        ]
    (out / "part_sheet.md").write_text("\n".join(lines), encoding="utf-8")
    (out / "session_commands.txt").write_text("\n".join(commands), encoding="utf-8")
    return {"parts": len(plan), "sessions": len(sessions), "per_class": dict(Counter(p["class"] for p in plan))}


def pilot_report(plan: list[dict], rows: list[dict], log: list[dict]) -> dict:
    """The pilot's exit criteria, computed: coverage, images per part, scene mix, effort and disputes."""
    import statistics  # noqa: PLC0415

    per_part = Counter((r.get("part_id") or "").strip() for r in rows)
    missing = [p["part_id"] for p in plan if per_part[p["part_id"]] == 0]
    scenes = Counter(r["scene_type"] for r in rows)
    minutes = lambda key: [float(r[key]) for r in log if (r.get(key) or "").strip()]  # noqa: E731
    capture, first, second = minutes("capture_minutes"), minutes("annotator1_minutes"), minutes("annotator2_minutes")
    disputed = sum(int(r["disputed"]) for r in log if (r.get("disputed") or "").strip())
    counts = [per_part[p["part_id"]] for p in plan if per_part[p["part_id"]]]
    return {
        "parts_planned": len(plan), "parts_captured": len(plan) - len(missing), "missing_parts": missing,
        "missing_per_class": dict(Counter(p["class"] for p in plan if p["part_id"] in missing)),
        "images": len(rows), "images_per_part_min": min(counts) if counts else 0,
        "images_per_part_median": statistics.median(counts) if counts else 0,
        "scene_mix": dict(scenes),
        "minutes_per_part": {"capture": round(statistics.mean(capture), 1) if capture else None,
                             "annotation_1": round(statistics.mean(first), 1) if first else None,
                             "annotation_2": round(statistics.mean(second), 1) if second else None},
        "disputed_boxes": disputed,
        "log_complete": bool(log) and all((r.get("capture_minutes") or "").strip() for r in log),
        "exit_ready": not missing and bool(log) and all((r.get("capture_minutes") or "").strip() for r in log),
    }  # fmt: skip


def validate_plan(rows: list[dict], plan: list[dict]) -> list[str]:
    """Problems when captured images do not follow the plan (part or session in the wrong split)."""
    split_of_part = {p["part_id"]: p["planned_split"] for p in plan}
    split_of_session = {}
    for p in plan:
        split_of_session.setdefault(p["session_id"], p["planned_split"])
    problems, seen = [], {}
    for row in rows:
        part, session = (row.get("part_id") or "").strip(), row["session_id"].strip()
        if part and part not in split_of_part:
            problems.append(f"{row['image']}: part {part} is not in the capture plan")
            continue
        if session not in split_of_session:
            problems.append(f"{row['image']}: session {session} is not in the capture plan")
        if part and session in split_of_session and split_of_part[part] != split_of_session[session]:
            problems.append(
                f"{row['image']}: part {part} ({split_of_part[part]}) captured in a {split_of_session[session]} session"
            )
        if part:
            seen.setdefault(part, set()).add(split_of_part[part])
    return sorted(set(problems))


def read_manifest(path: Path) -> list[dict]:
    with path.open(encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        missing = [f for f in FIELDS if f not in (reader.fieldnames or [])]
        if missing:
            raise ManifestError(f"manifest lacks columns: {missing}")
        return list(reader)


def validate(rows: list[dict], images: Path) -> dict:
    problems: list[str] = []
    seen_sha: dict[str, str] = {}
    scenes: Counter = Counter()
    for row in rows:
        name = row["image"]
        for field in REQUIRED:
            if not (row.get(field) or "").strip():
                problems.append(f"{name}: empty required field {field}")
        path = images / name
        if not path.is_file():
            problems.append(f"{name}: file not found")
            continue
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        if digest != row["sha256"].strip().lower():
            problems.append(f"{name}: sha256 differs from the manifest")
        if digest in seen_sha:
            problems.append(f"{name}: byte-identical to {seen_sha[digest]}")
        seen_sha.setdefault(digest, name)
        try:
            width, height = image_size(path)
            if min(width, height) < MIN_SIDE:
                problems.append(f"{name}: {width}x{height} is below the {MIN_SIDE}px minimum side")
        except ManifestError as error:
            problems.append(str(error))
        if row["scene_type"] not in SCENES:
            problems.append(f"{name}: scene_type must be one of {sorted(SCENES)}")
        scenes[row["scene_type"]] += 1
        if row["scene_type"] != "empty" and not (row.get("part_id") or "").strip():
            problems.append(f"{name}: part_id is required unless scene_type is empty")
        if (row.get("scale_target_outside_boxes") or "").strip().lower() not in {"yes", "no", "true", "false"}:
            problems.append(f"{name}: scale_target_outside_boxes must be yes or no")
    total = len(rows) or 1
    if scenes["empty"] / total < MIN_EMPTY_SHARE:
        problems.append(f"empty controls are {scenes['empty'] / total:.0%}, at least {MIN_EMPTY_SHARE:.0%} required")
    multi = scenes["multi"] + scenes["clutter"] + scenes["occlusion"]
    if multi / total < MIN_MULTI_SHARE:
        problems.append(f"multi-object scenes are {multi / total:.0%}, at least {MIN_MULTI_SHARE:.0%} required")
    return {"images": len(rows), "scenes": dict(scenes), "problems": problems, "ok": not problems}


def groups(rows: list[dict]) -> list[dict]:
    """One group per connected set of images sharing a part, a burst or a session."""
    parent = {row["image"]: row["image"] for row in rows}

    def find(item: str) -> str:
        while parent[item] != item:
            parent[item] = parent[parent[item]]
            item = parent[item]
        return item

    keys: dict[tuple[str, str], str] = {}
    for row in rows:
        for kind in ("part_id", "burst_id", "session_id"):
            value = (row.get(kind) or "").strip()
            if not value:
                continue
            anchor = keys.setdefault((kind, value), row["image"])
            a, b = find(anchor), find(row["image"])
            if a != b:
                parent[max(a, b)] = min(a, b)
    return [
        {"image": row["image"], "source_group": "wc-" + hashlib.sha256(find(row["image"]).encode()).hexdigest()[:10]}
        for row in rows
    ]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("template").add_argument("--out", type=Path, required=True)
    check = commands.add_parser("validate")
    check.add_argument("--manifest", type=Path, required=True)
    check.add_argument("--images", type=Path, required=True)
    planner = commands.add_parser("plan")
    planner.add_argument("--out", type=Path, required=True)
    planner.add_argument("--pilot", action="store_true", help="the 10-parts-per-class rehearsal, never reusable")
    planner.add_argument("--parts-per-class", type=int)
    planner.add_argument("--ratios", default="0.5,0.2,0.3")
    planner.add_argument("--parts-per-session", type=int, default=12)
    planner.add_argument("--seed", type=int, default=42)
    kit = commands.add_parser("pilot-kit")
    kit.add_argument("--plan", type=Path, required=True)
    kit.add_argument("--out", type=Path, required=True)
    rep = commands.add_parser("pilot-report")
    rep.add_argument("--plan", type=Path, required=True)
    rep.add_argument("--manifest", type=Path, action="append", required=True)
    rep.add_argument("--log", type=Path, required=True)
    exclude = commands.add_parser("pilot-exclude")
    exclude.add_argument("--manifest", type=Path, required=True)
    exclude.add_argument("--out", type=Path, required=True)
    check.add_argument("--plan", type=Path, help="capture_plan.csv: also check that parts and sessions follow it")
    start = commands.add_parser("init")
    start.add_argument("--images", type=Path, required=True)
    start.add_argument("--out", type=Path, required=True)
    start.add_argument("--burst-gap", type=float, default=5.0)
    for name in ("session_id", "lot_id", "operator", "camera_id", "lighting", "background", "consent_ref"):
        start.add_argument("--" + name.replace("_", "-"), required=True)
    for name, default in (
        ("exposure_ms", ""),
        ("white_balance_k", ""),
        ("focus_locked", "yes"),
        ("scale_target_outside_boxes", "yes"),
    ):
        start.add_argument("--" + name.replace("_", "-"), default=default)
    grouping = commands.add_parser("groups")
    grouping.add_argument("--manifest", type=Path, required=True)
    grouping.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    try:
        if args.command == "template":
            with args.out.open("w", encoding="utf-8", newline="") as handle:
                csv.writer(handle).writerow(FIELDS)
            return 0
        if args.command == "plan":
            if args.pilot:
                plan = make_pilot_plan(args.parts_per_class or 10, args.parts_per_session, args.seed)
            else:
                plan = make_plan(args.parts_per_class or 150, tuple(float(v) for v in args.ratios.split(",")),
                                 args.parts_per_session, args.seed)  # fmt: skip
            with args.out.open("w", encoding="utf-8", newline="") as handle:
                writer = csv.DictWriter(handle, fieldnames=list(plan[0]))
                writer.writeheader()
                writer.writerows(plan)
            print(f"{len(plan)} parts in {len({p['session_id'] for p in plan})} sessions")
            return 0
        if args.command == "init":
            keys = (
                "session_id", "lot_id", "operator", "camera_id", "lighting", "background", "consent_ref",
                "exposure_ms", "white_balance_k", "focus_locked", "scale_target_outside_boxes",
            )  # fmt: skip
            rows = init_manifest(args.images, {k: getattr(args, k) for k in keys}, args.burst_gap)
            with args.out.open("w", encoding="utf-8", newline="") as handle:
                writer = csv.DictWriter(handle, fieldnames=FIELDS)
                writer.writeheader()
                writer.writerows(rows)
            print(f"{len(rows)} images listed; fill part_id, scene_type and classes_present, then run validate")
            return 0
        if args.command == "pilot-kit":
            with args.plan.open(encoding="utf-8-sig", newline="") as handle:
                print(pilot_kit(list(csv.DictReader(handle)), args.out))
            return 0
        if args.command == "pilot-report":
            with args.plan.open(encoding="utf-8-sig", newline="") as handle:
                plan = list(csv.DictReader(handle))
            with args.log.open(encoding="utf-8-sig", newline="") as handle:
                log = list(csv.DictReader(handle))
            report = pilot_report(plan, [r for m in args.manifest for r in read_manifest(m)], log)
            print(json.dumps(report, indent=1))
            return 0 if report["exit_ready"] else 1
        rows = read_manifest(args.manifest)
        if args.command == "pilot-exclude":
            with args.out.open("w", encoding="utf-8", newline="") as handle:
                writer = csv.DictWriter(handle, fieldnames=["image", "unresolved_boxes"])
                writer.writeheader()
                writer.writerows(pilot_exclusions(rows))
            print(f"{len(pilot_exclusions(rows))} pilot images listed")
            return 0
        if args.command == "validate":
            report = validate(rows, args.images)
            if args.plan:
                with args.plan.open(encoding="utf-8-sig", newline="") as handle:
                    plan = list(csv.DictReader(handle))
                extra = validate_plan(rows, plan)
                if plan and all(p["planned_split"] == "pilot" for p in plan):
                    report["pilot_coverage"] = pilot_coverage(rows, plan)
                    extra += [f"pilot part(s) not captured: {report['pilot_coverage']['missing_per_class']}"] * bool(
                        report["pilot_coverage"]["missing_per_class"]
                    )
                report["problems"] += extra
                report["ok"] = not report["problems"]
            print(report)
            return 0 if report["ok"] else 1
        result = groups(rows)
        with args.out.open("w", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=["image", "source_group"])
            writer.writeheader()
            writer.writerows(result)
        print(f"{len(result)} images in {len({r['source_group'] for r in result})} groups")
    except (ManifestError, OSError, KeyError) as error:
        print(f"refused: {error}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
