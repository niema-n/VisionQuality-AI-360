"""Blind, stratified bolt/screw spot check of Roboflow mechanical fasteners, with traceability to the original labels.

  bolt_screw_review.py select   --source DIR --groups CSV --out DIR [--per-class 30] [--seed 42]
  bolt_screw_review.py cvat     --out DIR --password-file F [--reviewers 2]
  bolt_screw_review.py score    --out DIR --password-file F
`select` draws 30 Bolt and 30 Screw boxes of the harmonised source (images/, labels/, provenance.csv, groups.csv of
harmonize_source.py): one image per pixel group across both classes (so no augmented copy of an already drawn
photo), stratified by box size (three equal-count tertiles) and by the contributor's split.
Each image is copied under a neutral name (SC-001.png, in
random order) into <out>/images so that nothing in CVAT reveals the original class; the box keeps its geometry and a
neutral label. <out>/review_manifest.csv is the trace: neutral name, source image and SHA-256, label file SHA-256, the
original YOLO line, original class, group, split, stratum, and (after `cvat`) the CVAT project 17 task and frame.
`cvat` creates one project with the decision list as its guide and one task per reviewer with identical content.
`score` reads the reviewers' decisions back, compares them with the original class and writes report.json:
per class agreement, the confusion matrix, Wilson 95 % bounds, inter-reviewer agreement and the verdict.
Verdict rule (proposed, to be signed before looking at results): a class passes when at most MAX_DISAGREE of its 30
boxes are decided otherwise or unclear by the consensus of the reviewers; otherwise the class of that source is
relabelled, down-weighted or dropped. The password is read from a file and never printed.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import importlib.util
import json
import math
import random
import shutil
import sys
from collections import Counter, defaultdict
from pathlib import Path
from xml.sax.saxutils import quoteattr

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import merge_sources  # noqa: E402

CLASS_IDS = {"Bolt": 0, "Screw": 2}
DECISIONS = ["undecided", "bolt", "screw", "nut", "washer", "unclear", "not_a_fastener"]
CUES = ["none", "recess_drive", "pointed_or_self_tapping", "nut_paired_or_plain_grip", "carriage_eye_or_u",
        "fully_threaded_hex", "no_head_visible", "too_small_or_blurred"]  # fmt: skip
MAX_DISAGREE = 3
LABEL = "fastener"
CVAT = "http://localhost:8088"
PROJECT = "Bolt/Screw spot check - blind review of Roboflow mechanical fasteners (project 17 is the source)"
GUIDE = """# Bolt / screw spot check - blind review

You see 60 images, one box each, with a neutral label. **Do not open project 17 or any file that names the original
class.** For each box set `decision`, and `cue` for the clue that decided it. Do not move or resize the box.

## Decision list (the project's, thread length alone never decides)
Decide in this order and stop at the first clear answer:
1. Recess drive (slot, Phillips, Torx, hexagon socket) on a countersunk, pan, button or cheese head: **screw**.
2. Sharp point, wood or self-tapping thread: **screw**.
3. Hexagon, square, flange, carriage, eye or U fastener made for a nut: **bolt** if a nut is paired, the shank has a
   plain grip, or it is a carriage, eye or U type. A fully threaded hex-head part alone is by designation a screw but
   weak: choose `fully_threaded_hex` as the cue and your best decision.
4. A nut or washer in the same photograph proves nothing without another cue.
5. **nut**: internally threaded. **washer**: flat or spring ring.
6. Head not visible, too small or too blurred to apply the list: `unclear` (with cue `no_head_visible` or
   `too_small_or_blurred`). Do not guess.

## Attributes
`decision` one of bolt, screw, nut, washer, unclear, not_a_fastener; `cue` as above; `note` free text for anything odd.
Two reviewers work separately on identical tasks and do not discuss before both finish.
"""


def project_name(rules: str) -> str:
    return PROJECT if rules == "v1" else f"{PROJECT} - rule 3 {rules} (independent sample)"


def guide_for(version: str | None = None) -> str:
    """The review guide under a version of rule 3 (taxonomy_rules.json); default: the adopted version."""
    import re  # noqa: PLC0415

    document = json.loads((HERE / "taxonomy_rules.json").read_text(encoding="utf-8"))
    rules, version = document["versions"], version or document["adopted"]
    if version not in rules:
        raise ValueError(f"unknown rule version {version!r}")
    if version == "v1":
        return GUIDE
    text = re.sub(r"\n3\. .*?\n4\. ", "\n3. " + rules[version]["rule_3"] + "\n4. ", GUIDE, flags=re.S)
    return (
        f"> **Rule 3 {version.upper()} ({rules[version]['status'].upper()}).** "
        + rules[version]["scope"]
        + "\n\n"
        + text
    )


def wilson(k: int, n: int, z: float = 1.96) -> tuple[float, float]:
    if n == 0:
        return (0.0, 1.0)
    p = k / n
    d = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / d
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return (round(max(0.0, centre - half), 3), round(min(1.0, centre + half), 3))


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read_csv(path: Path) -> list[dict]:
    with path.open(encoding="utf-8-sig", newline="") as handle:
        return list(csv.DictReader(handle))


def candidates(source: Path, groups_csv: Path) -> list[dict]:
    """Every image that holds exactly one Bolt or Screw box, with its group, split and relative box area."""
    group_of = {r["image"]: r["group_id"] for r in read_csv(groups_csv)}
    meta = {r["image"]: r for r in read_csv(source / "provenance.csv")}
    rows = []
    for label in sorted((source / "labels").glob("*.txt")):
        lines = [ln for ln in label.read_text(encoding="utf-8").splitlines() if ln.strip()]
        if len(lines) != 1:
            continue
        class_id = int(lines[0].split()[0])
        name = next((n for n in meta if Path(n).stem == label.stem), None)
        if name is None or class_id not in CLASS_IDS.values() or name not in group_of:
            continue
        cx, cy, w, h = (float(v) for v in lines[0].split()[1:])
        klass = "Bolt" if class_id == 0 else "Screw"
        rows.append({"image": name, "class": klass, "line": lines[0], "cx": cx, "cy": cy, "w": w, "h": h,
                     "area": w * h, "group_id": group_of[name], "photo": meta[name]["source_group"],
                     "split": meta[name]["original_split"]})  # fmt: skip
    return rows


def allocate(strata: dict[tuple, int], total: int) -> dict[tuple, int]:
    """Largest-remainder quotas proportional to the stratum sizes, never above a stratum's size."""
    size = sum(strata.values())
    raw = {k: total * v / size for k, v in strata.items()}
    quota = {k: min(strata[k], int(raw[k])) for k in strata}
    for k in sorted(strata, key=lambda k: raw[k] - int(raw[k]), reverse=True):
        if sum(quota.values()) >= total:
            break
        if quota[k] < strata[k]:
            quota[k] += 1
    while sum(quota.values()) < total:
        k = max((k for k in strata if quota[k] < strata[k]), key=lambda k: strata[k] - quota[k])
        quota[k] += 1
    return quota


def stratified_sample(rows: list[dict], klass: str, per_class: int, seed: int,
                      taken: set[str] | None = None) -> list[dict]:  # fmt: skip
    """per_class boxes of one class: one per pixel group, equal-count size tertiles x contributor split."""
    rng = random.Random(f"{seed}-{klass}")
    pool = [r for r in rows if r["class"] == klass and r["group_id"] not in (taken or set())]
    by_group: dict[str, list[dict]] = defaultdict(list)
    for row in sorted(pool, key=lambda r: r["image"]):
        by_group[row["group_id"]].append(row)
    one_per_group = [rng.choice(members) for _, members in sorted(by_group.items())]
    if len(one_per_group) < per_class:
        raise ValueError(f"only {len(one_per_group)} independent {klass} images, {per_class} needed")
    ordered = sorted(one_per_group, key=lambda r: r["area"])
    third = len(ordered) / 3
    for index, row in enumerate(ordered):
        row["tertile"] = "small" if index < third else "medium" if index < 2 * third else "large"
    strata: dict[tuple, list[dict]] = defaultdict(list)
    for row in ordered:
        strata[(row["tertile"], row["split"])].append(row)
    quota = allocate({k: len(v) for k, v in strata.items()}, per_class)
    chosen = []
    for key, members in sorted(strata.items()):
        rng.shuffle(members)
        chosen += members[: quota[key]]
    return chosen


def select(source: Path, groups_csv: Path, out: Path, per_class: int = 30, seed: int = 42,
           exclude: Path | None = None) -> list[dict]:  # fmt: skip
    if out.exists() and any(out.iterdir()):
        raise FileExistsError(f"output folder is not empty: {out}")
    rows = candidates(source, groups_csv)
    if exclude:  # an independent sample: nothing from the pixel groups or photos already reviewed
        used = read_csv(exclude)
        gone_groups, gone_photos = {r["group_id"] for r in used}, {r["photo"] for r in used}
        rows = [r for r in rows if r["group_id"] not in gone_groups and r["photo"] not in gone_photos]
    chosen = stratified_sample(rows, "Bolt", per_class, seed)
    chosen += stratified_sample(rows, "Screw", per_class, seed, {r["group_id"] for r in chosen})
    random.Random(seed).shuffle(chosen)
    (out / "images").mkdir(parents=True, exist_ok=True)
    manifest = []
    for number, row in enumerate(chosen, 1):
        image = source / "images" / row["image"]
        neutral = f"SC-{number:03d}{image.suffix.lower()}"
        shutil.copyfile(image, out / "images" / neutral)
        width, height = merge_sources.image_size(image)
        manifest.append({
            "review_image": neutral, "source_image": row["image"], "source_sha256": sha256(image),
            "label_sha256": sha256(source / "labels" / (Path(row["image"]).stem + ".txt")),
            "original_class": row["class"], "original_yolo_line": row["line"], "width": width, "height": height,
            "xtl": round((row["cx"] - row["w"] / 2) * width, 2), "ytl": round((row["cy"] - row["h"] / 2) * height, 2),
            "xbr": round((row["cx"] + row["w"] / 2) * width, 2), "ybr": round((row["cy"] + row["h"] / 2) * height, 2),
            "group_id": row["group_id"], "photo": row["photo"], "contributor_split": row["split"],
            "size_tertile": row["tertile"], "stratum": f"{row['class']}/{row['tertile']}/{row['split']}",
            "cvat_project17_task": "", "cvat_project17_frame": "",
        })  # fmt: skip
    write_manifest(out / "review_manifest.csv", manifest)
    return manifest


def write_manifest(path: Path, rows: list[dict]) -> None:
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def preset(name: str, proposals: dict[str, dict] | None) -> str:
    """The three attributes of a box: undecided, or an AI proposal (escaped)."""
    from xml.sax.saxutils import escape  # noqa: PLC0415

    item = (proposals or {}).get(name)
    decision, cue, note = (item["decision"], item["cue"], item["note"]) if item else ("undecided", "none", "")
    return (f'<attribute name="decision">{decision}</attribute><attribute name="cue">{cue}</attribute>'
            f'<attribute name="note">{escape(note)}</attribute>')  # fmt: skip


def annotation_xml(rows: list[dict], proposals: dict[str, dict] | None = None) -> str:
    out = ['<?xml version="1.0" encoding="utf-8"?>', "<annotations><version>1.1</version>"]
    for index, row in enumerate(rows):
        out.append(f'<image id="{index}" name={quoteattr(row["review_image"])} width="{row["width"]}" '
                   f'height="{row["height"]}">')  # fmt: skip
        out.append(f'<box label="{LABEL}" source="file" occluded="0" xtl="{row["xtl"]}" ytl="{row["ytl"]}" '
                   f'xbr="{row["xbr"]}" ybr="{row["ybr"]}" z_order="0">'
                   + preset(row["review_image"], proposals) + '</box></image>')  # fmt: skip
    return "\n".join(out + ["</annotations>"])


def load_cvat_client():
    spec = importlib.util.spec_from_file_location("cvat_review_import", HERE / "cvat_review_import.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules["cvat_review_import"] = module
    spec.loader.exec_module(module)
    return module


def trace_project17(cvat, manifest: list[dict], project: int = 17) -> None:
    """Fill in where each source image lives in the source CVAT project (task id and frame index)."""
    where = {}
    page = 1
    while True:
        reply = cvat.call("GET", f"/api/tasks?project_id={project}&page_size=100&page={page}")
        for task in reply["results"]:
            frames = cvat.call("GET", f"/api/tasks/{task['id']}/data/meta")["frames"]
            where.update({f["name"]: (task["id"], index) for index, f in enumerate(frames)})
        if not reply.get("next"):
            break
        page += 1
    for row in manifest:
        if row["source_image"] in where:
            row["cvat_project17_task"], row["cvat_project17_frame"] = where[row["source_image"]]


def create_in_cvat(out: Path, password_file: Path, reviewers: int, cvat_url: str = CVAT, rules: str = "v2") -> dict:
    import io  # noqa: PLC0415
    import urllib.parse  # noqa: PLC0415
    import zipfile  # noqa: PLC0415

    base = load_cvat_client()
    cvat = base.Cvat(cvat_url, "vq-reviewer", password_file.read_text(encoding="ascii").strip())
    manifest = read_csv(out / "review_manifest.csv")
    trace_project17(cvat, manifest)
    attributes = [
        {
            "name": "decision",
            "mutable": True,
            "input_type": "select",
            "default_value": "undecided",
            "values": DECISIONS,
        },
        {"name": "cue", "mutable": True, "input_type": "select", "default_value": "none", "values": CUES},
        {"name": "note", "mutable": True, "input_type": "text", "default_value": "", "values": []},
    ]
    labels = [{"name": LABEL, "attributes": attributes}]
    project = cvat.call("POST", "/api/projects", {"name": project_name(rules), "labels": labels})["id"]
    cvat.call("POST", "/api/guides", {"project_id": project, "markdown": guide_for(rules)})
    tasks = []
    for number in range(1, reviewers + 1):
        name = f"Bolt-Screw spot check, 60 images, reviewer {number}"
        task = base.create_task(cvat, project, name, [out / "images" / r["review_image"] for r in manifest])
        payload = io.BytesIO()
        with zipfile.ZipFile(payload, "w") as archive:
            archive.writestr("annotations.xml", annotation_xml(manifest))
        reply = cvat.call("POST", f"/api/tasks/{task}/annotations?format={urllib.parse.quote('CVAT 1.1')}",
                          multipart=[("annotation_file", payload.getvalue(), "preload.zip")])  # fmt: skip
        if "rq_id" in reply:
            cvat.wait(reply["rq_id"], "preload")
        tasks.append(task)
    write_manifest(out / "review_manifest.csv", manifest)
    state = {"project": project, "tasks": tasks, "source_project": 17}
    (out / "cvat_state.json").write_text(json.dumps(state, indent=1), encoding="utf-8")
    return state


QUEUE_FIELDS = [
    "priority",
    "image",
    "original_class",
    "ai_decision",
    "ai_cue",
    "ai_confidence",
    "size_tertile",
    "source_image",
    "ai_note",
]
AI_TASK_NAME = "AI PROPOSALS (Claude) - NOT a human validation, not a reviewer, do not score"


def load_proposals(path: Path) -> dict[str, dict]:
    document = json.loads(path.read_text(encoding="utf-8"))
    if "NOT a human validation" not in document.get("validation", ""):
        raise ValueError("the proposals file must state that it is not a human validation")
    return {row["file"]: row for row in document["images"]}


def create_ai_task(
    out: Path,
    password_file: Path,
    proposals_path: Path,
    cvat_url: str = CVAT,
    task_name: str | None = None,
    info_name: str = "ai_task.json",
) -> dict:
    """A separate task of the same project with the AI proposals preloaded; tasks 126 and 127 are not touched and the
    score command never reads this task (it is not listed in cvat_state.json)."""
    import io  # noqa: PLC0415
    import urllib.parse  # noqa: PLC0415
    import zipfile  # noqa: PLC0415

    base = load_cvat_client()
    cvat = base.Cvat(cvat_url, "vq-reviewer", password_file.read_text(encoding="ascii").strip())
    state = json.loads((out / "cvat_state.json").read_text(encoding="utf-8"))
    manifest = read_csv(out / "review_manifest.csv")
    proposals = load_proposals(proposals_path)
    task = base.create_task(
        cvat, state["project"], task_name or AI_TASK_NAME, [out / "images" / r["review_image"] for r in manifest]
    )
    payload = io.BytesIO()
    with zipfile.ZipFile(payload, "w") as archive:
        archive.writestr("annotations.xml", annotation_xml(manifest, proposals))
    reply = cvat.call("POST", f"/api/tasks/{task}/annotations?format={urllib.parse.quote('CVAT 1.1')}",
                      multipart=[("annotation_file", payload.getvalue(), "ai.zip")])  # fmt: skip
    if "rq_id" in reply:
        cvat.wait(reply["rq_id"], "AI preload")
    info = {"ai_task": task, "project": state["project"], "human_tasks_untouched": state["tasks"],
            "proposals_sha256": hashlib.sha256(proposals_path.read_bytes()).hexdigest()}  # fmt: skip
    (out / "ai_review" / info_name).write_text(json.dumps(info, indent=1), encoding="utf-8")
    return info


def compare_ai(manifest: list[dict], proposals: dict[str, dict]) -> dict:
    """AI proposals against the original classes (read only now, after the proposals were written), with priorities.

    Priority 1: the AI disagrees with high confidence (possible original label error). Priority 2: the AI disagrees
    with low confidence (the cut between bolt and screw is ambiguous: a human must arbitrate). Priority 3: agreement
    with low confidence (do not count it as confirmation). `unclear` always goes to a human."""
    rows, stats = [], {}
    for row in manifest:
        ai = proposals[row["review_image"]]
        original = row["original_class"].lower()
        agree = ai["decision"] == original
        bucket = stats.setdefault(original, {"boxes": 0, "agree": 0, "disagree": 0, "unclear": 0, "high": 0, "low": 0,
                                             "agree_high": 0, "agree_low": 0, "decided_as": {}})  # fmt: skip
        bucket["boxes"] += 1
        bucket["agree" if agree else "disagree"] += 1
        bucket["unclear"] += ai["decision"] == "unclear"
        bucket[ai["confidence"]] += 1
        bucket["agree_" + ai["confidence"]] += agree
        bucket["decided_as"][ai["decision"]] = bucket["decided_as"].get(ai["decision"], 0) + 1
        if ai["decision"] == "unclear":
            priority = 1
        elif not agree:
            priority = 1 if ai["confidence"] == "high" else 2
        else:
            priority = 3 if ai["confidence"] == "low" else 0
        if priority:
            rows.append({"priority": priority, "image": row["review_image"], "original_class": row["original_class"],
                         "ai_decision": ai["decision"], "ai_cue": ai["cue"], "ai_confidence": ai["confidence"],
                         "size_tertile": row["size_tertile"], "source_image": row["source_image"],
                         "ai_note": ai["note"]})  # fmt: skip
    rows.sort(key=lambda r: (r["priority"], r["original_class"], r["image"]))
    for bucket in stats.values():
        low, high = wilson(bucket["agree"], bucket["boxes"])
        bucket["agreement"] = round(bucket["agree"] / bucket["boxes"], 3)
        bucket["wilson95"] = [low, high]
    counts = {p: sum(1 for r in rows if r["priority"] == p) for p in (1, 2, 3)}
    return {"validation": "AI proposal compared with the original labels; NOT a human validation",
            "per_original_class": stats, "priority_counts": counts, "needs_human": len(rows),
            "queue": rows}  # fmt: skip


def fetch_decisions(out: Path, password_file: Path, cvat_url: str = CVAT) -> dict[int, dict[str, str]]:
    base = load_cvat_client()
    cvat = base.Cvat(cvat_url, "vq-reviewer", password_file.read_text(encoding="ascii").strip())
    state = json.loads((out / "cvat_state.json").read_text(encoding="utf-8"))
    spec = {a["id"]: a["name"] for lab in cvat.call("GET", f"/api/labels?project_id={state['project']}")["results"]
            for a in lab["attributes"]}  # fmt: skip
    result = {}
    for task in state["tasks"]:
        frames = [f["name"] for f in cvat.call("GET", f"/api/tasks/{task}/data/meta")["frames"]]
        decisions = {}
        for shape in cvat.call("GET", f"/api/tasks/{task}/annotations")["shapes"]:
            attrs = {spec[a["spec_id"]]: a["value"] for a in shape["attributes"]}
            decisions[frames[shape["frame"]]] = attrs.get("decision", "undecided")
        result[task] = decisions
    return result


def consensus(decisions: list[str]) -> str:
    """The shared decision of the reviewers, `split` when they differ, `undecided` while anyone has not decided."""
    if "undecided" in decisions:
        return "undecided"
    return decisions[0] if len(set(decisions)) == 1 else "split"


def score(manifest: list[dict], by_reviewer: dict[int, dict[str, str]]) -> dict:
    """Agreement of the reviewers' blind decisions with the original classes. Pure, so it can be tested."""
    names = [r["review_image"] for r in manifest]
    original = {r["review_image"]: r["original_class"].lower() for r in manifest}
    final = {n: consensus([d.get(n, "undecided") for d in by_reviewer.values()]) for n in names}
    pending = sum(1 for v in final.values() if v == "undecided")
    report: dict = {"images": len(names), "reviewers": len(by_reviewer), "undecided": pending, "classes": {}}
    for klass in ("bolt", "screw"):
        subset = [n for n in names if original[n] == klass]
        agree = sum(1 for n in subset if final[n] == klass)
        wrong = len(subset) - agree
        low, high = wilson(agree, len(subset))
        confusion = Counter(final[n] for n in subset)
        report["classes"][klass] = {
            "boxes": len(subset), "agree": agree, "disagree_or_unclear": wrong, "wilson95": [low, high],
            "decided_as": dict(confusion), "passes": pending == 0 and wrong <= MAX_DISAGREE,
        }  # fmt: skip
    if len(by_reviewer) > 1:
        pairs = list(by_reviewer.values())
        same = sum(1 for n in names if len({d.get(n) for d in pairs}) == 1 and pairs[0].get(n) != "undecided")
        report["inter_reviewer_agreement"] = round(same / len(names), 3)
    if pending:
        report["verdict"] = "PENDING: reviewers have not decided every box"
    elif all(c["passes"] for c in report["classes"].values()):
        report["verdict"] = "PASS: both classes within the tolerance"
    else:
        report["verdict"] = "FAIL: relabel, down-weight or drop the failing class of this source"
    report["max_disagree_per_class"] = MAX_DISAGREE
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    commands = parser.add_subparsers(dest="command", required=True)
    one = commands.add_parser("select")
    one.add_argument("--source", type=Path, required=True)
    one.add_argument("--groups", type=Path, required=True)
    one.add_argument("--out", type=Path, required=True)
    one.add_argument("--per-class", type=int, default=30)
    one.add_argument("--seed", type=int, default=42)
    one.add_argument("--exclude-manifest", type=Path, help="review_manifest.csv of an earlier sample to keep apart")
    ai = commands.add_parser("ai-task")
    ai.add_argument("--out", type=Path, required=True)
    ai.add_argument("--password-file", type=Path, required=True)
    ai.add_argument("--proposals", type=Path, required=True)
    cmp = commands.add_parser("ai-compare")
    cmp.add_argument("--out", type=Path, required=True)
    cmp.add_argument("--proposals", type=Path, required=True)
    cmp.add_argument("--tag", default="", help="suffix of the output files, e.g. _v2, so that earlier results are kept")
    for name in ("cvat", "score"):
        sub = commands.add_parser(name)
        sub.add_argument("--out", type=Path, required=True)
        sub.add_argument("--password-file", type=Path, required=True)
        if name == "cvat":
            sub.add_argument("--reviewers", type=int, default=2)
            sub.add_argument("--rules", default="v2", help="version of rule 3 in the guide (v2 is adopted)")
    args = parser.parse_args()
    try:
        if args.command == "select":
            rows = select(args.source, args.groups, args.out, args.per_class, args.seed, args.exclude_manifest)
            print(json.dumps(dict(Counter(r["stratum"] for r in rows)), indent=1, sort_keys=True))
        elif args.command == "ai-task":
            (args.out / "ai_review").mkdir(exist_ok=True)
            print(json.dumps(create_ai_task(args.out, args.password_file, args.proposals)))
        elif args.command == "ai-compare":
            report = compare_ai(read_csv(args.out / "review_manifest.csv"), load_proposals(args.proposals))
            (args.out / "ai_review" / f"ai_comparison{args.tag}.json").write_text(
                json.dumps(report, indent=1), encoding="utf-8"
            )
            queue = report.pop("queue")
            with (args.out / "ai_review" / f"human_queue{args.tag}.csv").open(
                "w", encoding="utf-8", newline=""
            ) as handle:
                writer = csv.DictWriter(handle, fieldnames=QUEUE_FIELDS)
                writer.writeheader()
                writer.writerows(queue)
            print(json.dumps(report, indent=1))
        elif args.command == "cvat":
            print(json.dumps(create_in_cvat(args.out, args.password_file, args.reviewers, rules=args.rules)))
        else:
            report = score(read_csv(args.out / "review_manifest.csv"), fetch_decisions(args.out, args.password_file))
            (args.out / "report.json").write_text(json.dumps(report, indent=1), encoding="utf-8")
            print(json.dumps(report, indent=1))
    except (OSError, ValueError, RuntimeError, KeyError) as error:
        print(f"refused: {error}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
