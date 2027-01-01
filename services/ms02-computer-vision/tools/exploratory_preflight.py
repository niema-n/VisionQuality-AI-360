"""Check, on this machine, everything the exploratory Colab notebook will check, and list what is still unsigned.

  exploratory_preflight.py --bundle bundle.zip --receipt qualification.json [--assignments A.csv]
        [--notebook colab_yolo_exploratory.ipynb] [--spot-report report.json] [--simulation-pack DIR]
It signs nothing and never edits the receipt: a gate is GO only if a person wrote GO in it. It reports
  blocking   technical problems (digest not bound, file not as listed, test split, group across splits, a source that is
             not admissible, a SIM-/PILOT-/TECH- name, GPU budget over the cap, notebook executed or altered);
  pending    the gates that are not GO, and a GO that its evidence does not back (bolt_screw_spot_check GO while the
             spot-check report is missing or not PASS);
  info       counts, partitions, the overlap with the simulation pack (informational: a stream test scores nothing).
Exit 0 only when nothing is blocking and nothing is pending, so a Colab session is never started on an unready receipt.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import re
import shutil
import sys
import tempfile
import zipfile
from pathlib import Path, PurePosixPath

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import assemble_yolo as ay  # noqa: E402
import colab_receipt as cr  # noqa: E402
import merge_sources as ms  # noqa: E402

MAX_HOURS, MAX_EPOCHS = 2, 100
LOCAL_MAX_HOURS = 48  # local CPU run: a budget chosen after the one-epoch benchmark, always bounded
FORBIDDEN = ("SIM-", "PILOT-", "TECH-")


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def check_bundle(archive: Path, receipt: dict, blocking: list, info: dict, registry: dict) -> Path | None:
    """Extract to a temporary folder (caller removes it) and verify; returns the folder, or None when unsafe."""
    if sha256_file(archive) != receipt.get("approved_bundle_sha256"):
        blocking.append("the ZIP SHA-256 is not the one bound in the receipt")
    sidecar = archive.with_name(archive.name + ".sha256")
    if sidecar.is_file() and sidecar.read_text(encoding="utf-8").split()[0] != sha256_file(archive):
        blocking.append("the ZIP differs from its .sha256 file")
    folder = Path(tempfile.mkdtemp(prefix="preflight-"))
    with zipfile.ZipFile(archive) as z:
        bad = [i.filename for i in z.infolist() if PurePosixPath(i.filename).is_absolute()
               or ".." in PurePosixPath(i.filename).parts or "\\" in i.filename]  # fmt: skip
        if bad or z.testzip() is not None:
            blocking.append(f"unsafe or corrupt ZIP: {bad[:2]}")
            return None
        z.extractall(folder)
    try:
        info["verify_bundle"] = ay.verify_bundle(folder)
    except ay.AssembleError as error:
        blocking.append(f"bundle verification: {error}")
    if (folder / "groups.csv").is_file() and sha256_file(folder / "groups.csv") != receipt.get("groups_sha256"):
        blocking.append("groups.csv differs from the receipt")
    with (folder / "groups.csv").open(encoding="utf-8", newline="") as handle:
        groups = list(csv.DictReader(handle))
    if (folder / "test").exists() or {r["split"] for r in groups} - {"train", "valid"}:
        blocking.append("the bundle has a test split: the test stays closed to exploration")
    by_group: dict[str, set] = {}
    for row in groups:
        by_group.setdefault(row["group_id"], set()).add(row["split"])
    crossing = [g for g, s in by_group.items() if len(s) > 1]
    if crossing:
        blocking.append(f"{len(crossing)} groups cross train and valid")
    names = {r["source"] for r in groups}
    for source in sorted(names):
        status = (registry.get(source) or {}).get("decision", {}).get("status")
        if status not in cr.ADMISSIBLE:
            blocking.append(f"source {source} is not admissible (decision {status})")
    if names - set(receipt.get("sources_admitted", [])):
        blocking.append(f"sources not named by the receipt: {sorted(names - set(receipt.get('sources_admitted', [])))}")
    if any(r["image"].rsplit("/", 1)[-1].split("__", 1)[-1].startswith(FORBIDDEN) for r in groups):
        blocking.append("a SIM-, PILOT- or TECH- image is in the bundle")
    info["images"] = len(groups)
    info["groups"] = len(by_group)
    info["per_split"] = {s: sum(1 for r in groups if r["split"] == s) for s in ("train", "valid")}
    info["per_source"] = {n: sum(1 for r in groups if r["source"] == n) for n in sorted(names)}
    return folder


def check_receipt(receipt: dict, spot: dict | None, blocking: list, pending: list, local: bool = False) -> None:
    if receipt.get("stage") != "exploratory" or receipt.get("qualification") is not False:
        blocking.append("the receipt is not an exploratory one (stage and qualification)")
    if receipt.get("commercial_use") is not False:
        blocking.append("commercial_use must be false")
    cap = LOCAL_MAX_HOURS if local else MAX_HOURS
    if not 0 < float(receipt.get("max_hours") or 0) <= cap or int(receipt.get("epochs", 999)) > MAX_EPOCHS:
        blocking.append(f"GPU/CPU budget over the cap or not set ({cap} h, {MAX_EPOCHS} epochs)")
    if local and (receipt.get("compute") != "local_cpu" or int(receipt.get("imgsz", 9999)) > 640
                  or int(receipt.get("batch", 999)) > 16):  # fmt: skip
        blocking.append("a local receipt needs compute = local_cpu, imgsz <= 640 and batch <= 16")
    required = list(cr.EXPLORATORY_GATES)
    if "roboflow_mechanical_fasteners" not in receipt.get("sources_admitted", []):
        required.remove("bolt_screw_spot_check")
    for gate in required:
        if receipt.get(gate) != "GO":
            pending.append(f"{gate}: {str(receipt.get(gate))[:70]}")
    needs_review = "roboflow_mechanical_fasteners" in receipt.get("sources_admitted", [])
    if receipt.get("bolt_screw_spot_check") == "GO" and needs_review:
        verdict = str((spot or {}).get("verdict", ""))
        if verdict.startswith("PASS_ASSISTED"):
            if (
                ms.load_sources
                and json.loads((HERE / "taxonomy_rules.json").read_text(encoding="utf-8"))["assisted_protocol"][
                    "status"
                ]
                != "adopted"
            ):
                pending.append(
                    "the report is an AI-assisted PASS but the assisted protocol is not adopted by the owner yet"
                )
        elif verdict == "AI_DELEGATED_EXPLORATORY_ACCEPTED":
            rules = json.loads((HERE / "taxonomy_rules.json").read_text(encoding="utf-8"))
            rules = rules.get("ai_delegated_exploratory", {})
            if rules.get("status") != "accepted" or receipt.get("stage") != "exploratory":
                pending.append("the AI-delegated arbitration is not accepted by the owner for an exploratory run")
        elif not verdict.startswith("PASS"):
            pending.append("bolt_screw_spot_check is GO but there is no PASS report of the blind review behind it")


def check_notebook(path: Path, blocking: list, info: dict) -> None:
    book = json.loads(path.read_text(encoding="utf-8"))["cells"]
    code = ["".join(c["source"]) for c in book if c["cell_type"] == "code"]
    if any(c.get("outputs") or c.get("execution_count") is not None for c in book if c["cell_type"] == "code"):
        blocking.append("the notebook has stored outputs: it was executed")
    for name in ("yolo_eval", "class_balance"):
        embedded = next((s for s in code if s.startswith(f"%%writefile /content/{name}.py")), None)
        source = (HERE / f"{name}.py").read_text(encoding="utf-8").strip()
        if embedded is None or embedded.split("\n", 1)[1].strip() != source:
            blocking.append(f"the embedded {name} differs from the tested module")
    for cell in code:
        text = cell.split("\n", 1)[1] if cell.startswith("%%writefile") else cell
        compile(re.sub(r"^%pip.*$", "pass", text, flags=re.M), "cell", "exec")
    info["notebook_sha256"] = sha256_file(path)
    info["notebook_cells"] = len(book)


def simulation_overlap(folder: Path, pack: Path) -> dict:
    manifest = json.loads((pack / "simulation_pack.json").read_text(encoding="utf-8"))
    originals = {i["original_sha256"] for i in manifest["images"]} | {i["sha256"] for i in manifest["images"]}
    data = json.loads((folder / "dataset_manifest.json").read_text(encoding="utf-8"))
    overlap: dict[str, int] = {}
    for item in data["images"]:
        if item["sha256"] in originals:
            overlap[item["split"]] = overlap.get(item["split"], 0) + 1
    return {"pack_images": len(manifest["images"]), "same_bytes_in_bundle": overlap,
            "note": "informational: the simulation scores nothing, no model is evaluated on it"}  # fmt: skip


def preflight(bundle: Path, receipt_path: Path, assignments: Path | None = None, notebook: Path | None = None,
              spot_report: Path | None = None, pack: Path | None = None, local: bool = False) -> dict:  # fmt: skip
    receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
    blocking: list[str] = []
    pending: list[str] = []
    info: dict = {}
    folder = check_bundle(bundle, receipt, blocking, info, ms.load_sources())
    try:
        args = (folder, receipt, bundle, assignments, notebook, spot_report, pack, blocking, pending, info, local)
        return _finish(*args)
    finally:
        if folder:
            shutil.rmtree(folder, ignore_errors=True)  # the temporary extraction made by this check


def _finish(folder, receipt, bundle, assignments, notebook, spot_report, pack, blocking, pending, info, local) -> dict:
    if assignments and sha256_file(assignments) != receipt.get("assignments_sha256"):
        blocking.append("assignments.csv differs from the receipt")
    spot = json.loads(spot_report.read_text(encoding="utf-8")) if spot_report and spot_report.is_file() else None
    check_receipt(receipt, spot, blocking, pending, local)
    if notebook:
        check_notebook(notebook, blocking, info)
    if folder and pack:
        info["simulation_overlap"] = simulation_overlap(folder, pack)
    return {"ready": not blocking and not pending, "blocking": blocking, "pending": pending, "info": info,
            "bundle_zip": str(bundle), "bundle_sha256": sha256_file(bundle)}  # fmt: skip


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--bundle", type=Path, required=True)
    parser.add_argument("--receipt", type=Path, required=True)
    parser.add_argument("--assignments", type=Path)
    parser.add_argument("--notebook", type=Path)
    parser.add_argument("--spot-report", type=Path)
    parser.add_argument("--simulation-pack", type=Path)
    parser.add_argument("--local", action="store_true", help="local CPU receipt (see local_train.py)")
    args = parser.parse_args()
    try:
        report = preflight(args.bundle, args.receipt, args.assignments, args.notebook, args.spot_report,
                           args.simulation_pack, args.local)  # fmt: skip
    except (OSError, ValueError, KeyError, zipfile.BadZipFile) as error:
        print(f"refused: {error}", file=sys.stderr)
        return 2
    print(json.dumps(report, indent=1))
    return 0 if report["ready"] else 1


if __name__ == "__main__":
    sys.exit(main())
