"""Draft the Colab qualification receipt from a built bundle: it binds digests and facts and signs NOTHING.

  colab_receipt.py --bundle B.zip --assignments assignments.csv --template qualification.template.json --out draft.json

Filled from the files (never from memory): approved_bundle_sha256, assignments_sha256, groups_sha256 (the groups.csv
inside the ZIP, which is what the notebook re-hashes), webcam_eval_only (true only when every valid and test image
comes from the source `webcam`, and valid and test exist), non_commercial_sources (bundle sources whose licence in
external_sources.json forbids commercial use; a source the file does not know is listed as `unknown:<name>`), the
bundle facts (images and boxes per split and source) and the intended use (academic, non-commercial).
Every gate keeps the template value (PENDING) and `decision` stays NO-GO: a person signs the gates, this tool cannot.
The ZIP is read, never extracted to disk.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import sys
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
GATES = (
    "decision", "taxonomy_signoff", "source_rights_review", "webcam_independence_review", "partition_leakage_check",
    "sample_sufficiency_review", "thresholds_signed", "ultralytics_license_review",
)  # fmt: skip


EXPLORATORY_GATES = (
    "decision", "exploratory_training_authorized", "source_rights_review", "bolt_screw_spot_check",
    "ultralytics_license_review", "washer_strategy_review",
)  # fmt: skip
ADMISSIBLE = {"GO", "GO_CONDITIONAL", "GO_ACADEMIC"}


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def draft(bundle: Path, assignments: Path, template: dict, sources: dict) -> dict:
    receipt = json.loads(json.dumps(template))
    with zipfile.ZipFile(bundle) as archive:
        names = set(archive.namelist())
        for needed in ("groups.csv", "dataset_manifest.json", "bundle_manifest.json", "data.yaml"):
            if needed not in names:
                raise ValueError(f"the bundle has no {needed}")
        groups = list(csv.DictReader(io.StringIO(archive.read("groups.csv").decode("utf-8"))))
        manifest = json.loads(archive.read("dataset_manifest.json"))
        groups_bytes = archive.read("groups.csv")
    evaluation = [r for r in groups if r["split"] in ("valid", "test")]
    used = sorted({r["source"] for r in groups})
    non_commercial = set()
    for name in used:
        key = None if name == "webcam" else _resolve(sources, name)
        if name != "webcam" and (key is None or sources[key]["commercial_use"] is not True):
            non_commercial.add(key or f"unknown:{name}")
    receipt.update({
        "approved_bundle_sha256": digest(bundle.read_bytes()),
        "assignments_sha256": digest(assignments.read_bytes()),
        "groups_sha256": digest(groups_bytes),
        "webcam_eval_only": bool(evaluation) and all(r["source"] == "webcam" for r in evaluation),
        "intended_use": "academic_non_commercial",
        "commercial_use": False,
        "non_commercial_sources": sorted(non_commercial),
        "bundle_facts": {
            "images_per_source_and_split": manifest["per_source"],
            "boxes_per_class_and_split": manifest["boxes_per_class"],
            "groups": len({r["group_id"] for r in groups}),
            "webcam_groups_in_valid_and_test": len({r["group_id"] for r in evaluation if r["source"] == "webcam"}),
        },
    })  # fmt: skip
    for gate in GATES:
        receipt[gate] = template[gate]
    receipt["decision"] = "NO-GO"
    receipt["test_evaluation_approved"] = False
    receipt["frozen_sha256"] = None
    receipt["note"] = "DRAFT: digests and facts are filled, every gate still needs its written sign-off."
    return receipt


def draft_exploratory(bundle: Path, assignments: Path, template: dict, sources: dict) -> dict:
    """Receipt draft for an exploratory run: train and valid only, admissible sources only, nothing signed.

    The bundle source names must be the keys of external_sources.json; a source whose decision there is not GO,
    GO_CONDITIONAL or GO_ACADEMIC (NO_GO, HOLD) is refused, and so is a bundle that holds a test split."""
    receipt = json.loads(json.dumps(template))
    with zipfile.ZipFile(bundle) as archive:
        for needed in ("groups.csv", "dataset_manifest.json", "bundle_manifest.json", "data.yaml"):
            if needed not in archive.namelist():
                raise ValueError(f"the bundle has no {needed}")
        groups_bytes = archive.read("groups.csv")
        manifest = json.loads(archive.read("dataset_manifest.json"))
    groups = list(csv.DictReader(io.StringIO(groups_bytes.decode("utf-8"))))
    if {r["split"] for r in groups} - {"train", "valid"}:
        raise ValueError("an exploratory bundle holds train and valid only: the test split stays closed")
    used = sorted({r["source"] for r in groups})
    for name in used:
        status = (sources.get(name) or {}).get("decision", {}).get("status")
        if status not in ADMISSIBLE:
            raise ValueError(f"source {name!r} is not admissible (decision: {status})")
    receipt.update({
        "approved_bundle_sha256": digest(bundle.read_bytes()),
        "assignments_sha256": digest(assignments.read_bytes()),
        "groups_sha256": digest(groups_bytes),
        "stage": "exploratory", "qualification": False, "intended_use": "academic_non_commercial",
        "commercial_use": False,
        "non_commercial_sources": sorted(n for n in used if sources[n]["commercial_use"] is not True),
        "sources_admitted": used,
        "bundle_facts": {
            "images_per_source_and_split": manifest["per_source"],
            "boxes_per_class_and_split": manifest["boxes_per_class"],
            "groups": len({r["group_id"] for r in groups}),
        },
    })  # fmt: skip
    for gate in EXPLORATORY_GATES:
        receipt[gate] = template[gate]
    receipt["decision"] = "NO-GO"
    receipt["note"] = "DRAFT: digests and facts filled, every gate needs its written sign-off. Exploration only."
    return receipt


def _resolve(sources: dict, name: str) -> str | None:
    """The external_sources.json key of a bundle source name (`mvtec` -> `mvtec_screws`), if there is exactly one."""
    found = [k for k in sources if k == name or k.split("_")[0] == name]
    return found[0] if len(found) == 1 else None


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--bundle", type=Path, required=True)
    parser.add_argument("--assignments", type=Path, required=True)
    parser.add_argument("--template", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--exploratory", action="store_true", help="exploratory receipt (train, valid only)")
    args = parser.parse_args()
    try:
        sources = json.loads((HERE / "external_sources.json").read_text(encoding="utf-8"))["sources"]
        template = json.loads(args.template.read_text(encoding="utf-8"))
        make = draft_exploratory if args.exploratory else draft
        receipt = make(args.bundle, args.assignments, template, sources)
    except (OSError, ValueError, KeyError, zipfile.BadZipFile) as error:
        print(f"refused: {error}", file=sys.stderr)
        return 2
    args.out.write_text(json.dumps(receipt, indent=1) + "\n", encoding="utf-8")
    print(json.dumps({k: receipt[k] for k in ("approved_bundle_sha256", "non_commercial_sources")}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
