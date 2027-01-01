"""Write the EXPLORATORY Colab notebook and its receipt template (never executed here, no output stored).

  build_exploratory_notebook.py --out-dir evidence/ms02-l15c
The final qualification notebook (colab_yolo_fasteners.ipynb) is not touched. This one differs on purpose: its valid
split is external and therefore optimistic, it has no test split, it freezes no threshold, it only admits sources whose
rights decision allows exploration, and every result it prints says EXPLORATORY. It embeds yolo_eval.py and
class_balance.py verbatim (both unit tested).
"""

# ruff: noqa: E501  (the embedded notebook cells keep their natural line length)
from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

HERE = Path(__file__).resolve().parent
NAME = "colab_yolo_exploratory.ipynb"
TEMPLATE = "qualification-yolo-exploratory.template.json"


def md(text: str) -> dict:
    return {"cell_type": "markdown", "metadata": {}, "source": text.strip("\n").splitlines(keepends=True)}


def code(text: str) -> dict:
    return {"cell_type": "code", "execution_count": None, "metadata": {}, "outputs": [],
            "source": text.strip("\n").splitlines(keepends=True)}  # fmt: skip


GATE = """
import json
from pathlib import Path

RECEIPT_PATH = Path('/content/qualification.json')
if not RECEIPT_PATH.is_file():
    raise RuntimeError('NO-GO: upload the reviewed qualification.json first; do not upload data')
receipt = json.loads(RECEIPT_PATH.read_text(encoding='utf-8'))
required = {
    'decision': 'GO',
    'exploratory_training_authorized': 'GO',  # only the project owner can write this, in their own words
    'source_rights_review': 'GO',             # every admitted source has a written rights decision
    'ultralytics_license_review': 'GO',       # AGPL-3.0 accepted for this academic exploration
    'washer_strategy_review': 'GO',
}
if 'roboflow_mechanical_fasteners' in receipt.get('sources_admitted', []):
    required['bolt_screw_spot_check'] = 'GO'  # the blind 30 + 30 review of CVAT project 20 passed
failed = {k: (receipt.get(k), v) for k, v in required.items() if receipt.get(k) != v}
if failed:
    raise RuntimeError(f'NO-GO: gates not passed: {failed}')
assert receipt.get('stage') == 'exploratory' and receipt.get('qualification') is False, 'this is not a qualification'
assert receipt.get('class_map') == ['Bolt', 'Nut', 'Screw', 'Washer'], 'unexpected class order'
for key in ('approved_bundle_sha256', 'assignments_sha256', 'groups_sha256'):
    assert receipt.get(key), f'GO receipt must bind {key}'
assert receipt.get('commercial_use') is False, 'exploration is academic and non-commercial'
assert receipt.get('sources_admitted'), 'name the admitted sources'
assert 0 < receipt['max_hours'] <= 2 and receipt['epochs'] <= 100, 'GPU budget exceeded'
balance = receipt['washer_balance']
assert 0 < balance['threshold'] <= 1 and 1 <= balance['max_repeat'] <= 4
print('Gates passed; EXPLORATORY run; sources =', receipt['sources_admitted'], '; budget h =', receipt['max_hours'])
"""

UPLOAD = """
import csv, hashlib, zipfile
from pathlib import PurePosixPath
from google.colab import files

uploads = files.upload()
if len(uploads) != 1:
    raise RuntimeError('Upload exactly one approved bundle ZIP')
ZIP_PATH = Path(next(iter(uploads))).resolve()

def sha256(path):
    digest = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for chunk in iter(lambda: stream.read(1 << 20), b''):
            digest.update(chunk)
    return digest.hexdigest()

if sha256(ZIP_PATH) != receipt['approved_bundle_sha256']:
    raise RuntimeError('NO-GO: bundle digest differs from the receipt')
DATA = Path('/content/bundle').resolve()
with zipfile.ZipFile(ZIP_PATH) as archive:
    for info in archive.infolist():
        member = PurePosixPath(info.filename)
        if member.is_absolute() or '..' in member.parts or '\\\\' in info.filename:
            raise RuntimeError(f'Unsafe ZIP path: {info.filename}')
    if archive.testzip() is not None:
        raise RuntimeError('ZIP CRC validation failed')
    archive.extractall(DATA)
manifest = json.loads((DATA / 'bundle_manifest.json').read_text(encoding='utf-8'))
listed = {item['path'] for item in manifest['files']}
on_disk = {p.relative_to(DATA).as_posix() for p in DATA.rglob('*') if p.is_file()} - {'bundle_manifest.json'}
if on_disk != listed:
    raise RuntimeError(f'NO-GO: undeclared or missing files: {sorted(on_disk ^ listed)[:3]}')
for item in manifest['files']:
    path = (DATA / item['path']).resolve()
    if DATA not in path.parents or path.stat().st_size != item['size'] or sha256(path) != item['sha256']:
        raise RuntimeError(f"File mismatch: {item['path']}")
if sha256(DATA / 'groups.csv') != receipt['groups_sha256']:
    raise RuntimeError('groups.csv differs from the receipt')
GROUPS = {r['image']: r for r in csv.DictReader((DATA / 'groups.csv').open(encoding='utf-8'))}
if (DATA / 'test').exists() or any(r['split'] not in ('train', 'valid') for r in GROUPS.values()):
    raise RuntimeError('NO-GO: an exploratory bundle has no test split; the test split stays closed')
foreign = {r['source'] for r in GROUPS.values()} - set(receipt['sources_admitted'])
if foreign:
    raise RuntimeError(f'NO-GO: sources not admitted by the receipt: {sorted(foreign)}')
by_group = {}
for r in GROUPS.values():
    by_group.setdefault(r['group_id'], set()).add(r['split'])
leaks = [g for g, s in by_group.items() if len(s) > 1]
if leaks:
    raise RuntimeError(f'NO-GO: groups cross splits: {leaks[:3]}')
print('Bundle verified:', len(manifest['files']), 'files;', len(GROUPS), 'images;', len(by_group), 'groups; train and valid only')
"""

TRAIN = """
import platform, sys
import torch
from ultralytics import YOLO
sys.path.insert(0, '/content')
import yolo_eval as ye
import class_balance as cb

assert torch.cuda.is_available(), 'Select a Colab GPU runtime first'
SEED, IMGSZ = 42, receipt.get('imgsz', 640)

# Washer balance, TRAIN list only: repeat the files of rare classes, never the validation list.
train_classes = {}
for key, row in GROUPS.items():
    if row['split'] != 'train':
        continue
    label = DATA / 'train' / 'labels' / (Path(key).stem + '.txt')
    train_classes[str((DATA / key).resolve())] = {int(line.split()[0]) for line in label.read_text().splitlines() if line.strip()}
paths, balance_report = cb.balanced_train_list(train_classes, receipt['washer_balance']['threshold'],
                                               receipt['washer_balance']['max_repeat'], SEED)
(DATA / 'train_balanced.txt').write_text('\\n'.join(paths) + '\\n', encoding='utf-8')
print('train list:', balance_report)
(DATA / 'exploratory.yaml').write_text(
    f"path: {DATA}\\ntrain: train_balanced.txt\\nval: valid/images\\nnames: {receipt['class_map']}\\n")

model = YOLO(receipt.get('weights', 'yolo26n.pt'))
model.train(data=str(DATA / 'exploratory.yaml'), imgsz=IMGSZ, epochs=receipt['epochs'], time=receipt['max_hours'],
            patience=receipt['patience'], batch=16, seed=SEED, workers=2, device=0, project='/content/runs/l15c',
            name='exploratory', exist_ok=False, deterministic=True, flipud=0.5, fliplr=0.5, degrees=0.0)
print({'python': platform.python_version(), 'torch': torch.__version__, 'cuda': torch.version.cuda, 'EXPLORATORY': True})
"""

RECORDS = """
from PIL import Image

def load_records(split, weights=None):
    runner = YOLO(weights) if weights else model
    records = []
    for key, row in GROUPS.items():
        if row['split'] != split:
            continue
        image = DATA / key
        width, height = Image.open(image).size
        gts = []
        label = DATA / split / 'labels' / (image.stem + '.txt')
        for line in label.read_text().splitlines():
            if line.strip():
                c, cx, cy, w, h = line.split()
                cx, cy, w, h = float(cx) * width, float(cy) * height, float(w) * width, float(h) * height
                gts.append((int(c), cx - w / 2, cy - h / 2, cx + w / 2, cy + h / 2))
        result = runner.predict(str(image), conf=0.001, iou=0.6, imgsz=IMGSZ, max_det=300, verbose=False, device=0)[0]
        preds = [(int(c), float(s), *map(float, b)) for b, s, c in
                 zip(result.boxes.xyxy.tolist(), result.boxes.conf.tolist(), result.boxes.cls.tolist())]
        records.append({'image': key, 'group': row['group_id'], 'source': row['source'], 'gts': gts, 'preds': preds,
                        'width': width, 'height': height})
    return records

valid_records = load_records('valid')
print('EXPLORATORY validation:', len(valid_records), 'images from', len({r['group'] for r in valid_records}), 'groups')
"""

REPORT = """
best = None
for conf in [i / 100 for i in range(5, 96, 5)]:
    counts = ye.class_counts(valid_records, conf)
    f1s = [ye.prf(c)['f1'] for c in counts.values() if c['tp'] + c['fn'] > 0]
    macro = sum(f1s) / len(f1s) if f1s else 0.0
    if best is None or macro > best[0]:
        best = (macro, conf)
CONF = best[1]
out = ye.report(valid_records, CONF, n_boot=1000, seed=SEED)
print('=== EXPLORATORY, NOT A QUALIFICATION RESULT: external validation, optimistic, no test, no frozen threshold ===')
print('mAP50 %.3f  mAP50-95 %.3f  (conf %.2f chosen on this same valid split)' % (out['map']['map50'] or 0, out['map']['map50_95'] or 0, CONF))
for name, row in out['per_class'].items():
    print(f"{name:7} tp {row['tp']:4} fp {row['fp']:4} fn {row['fn']:4}  P {row['precision']:.3f}  R {row['recall']:.3f}  F1 {row['f1']:.3f}")
print('per-source mAP50:', out['map50_by_source'])
washer = out['per_class'].get('Washer', {})
print('Washer support in valid:', washer.get('tp', 0) + washer.get('fn', 0), '(one source, one setup: read it as a smoke test)')
summary = {'EXPLORATORY': True, 'qualification': False, 'conf_chosen_on_valid': CONF, 'bundle_sha256': receipt['approved_bundle_sha256'],
           'checkpoint_sha256': sha256(Path(model.trainer.best)), 'sources': receipt['sources_admitted'],
           'balance': balance_report, 'metrics': out, 'license': 'AGPL-3.0 (ultralytics and weights); MVTec data are CC BY-NC-SA'}
Path('/content/exploratory_report.json').write_text(json.dumps(summary, indent=1, default=str))
print('exploratory_report.json sha256:', sha256('/content/exploratory_report.json'))
"""

CELLS = [
    md("""
# L15C exploratory YOLO26n run on external data: NOT the qualification

**Prepared only, never executed. NO-GO by default.** This notebook explores whether the pipeline learns the four classes on external, legally admitted, train-only sources with **grouped** partitions. It is distinct from the final qualification (`colab_yolo_fasteners.ipynb`): its validation split is external (optimistic), it has **no test split**, it freezes **no threshold**, its numbers support no claim, and its weights are never promoted. Only sources whose rights decision allows exploration may be in the bundle; the receipt lists them and the notebook refuses any other. Washer has a single source: rare images are repeated in the train list only.
"""),
    md("""
## 1. Gate

Upload only `qualification.json` first (template: `qualification-yolo-exploratory.template.json`). Any gate that is not GO stops the notebook before data is uploaded.
"""),
    code(GATE),
    md("""
## 2. Upload the exploratory bundle and verify every file

Built by `build_exploratory.py`: train and valid only, ZIP digest bound to the receipt, files exactly as listed, no group across splits, only admitted sources.
"""),
    code(UPLOAD),
    md("## 3. Evaluation and balance code (tested modules, embedded unchanged)"),
    "EVAL",
    "BALANCE",
    md("""
## 4. Install the pinned package

Nothing is downloaded before the gates pass. Ultralytics is AGPL-3.0 (see `docs/l15c-yolo-license.md`).
"""),
    code("""
ULTRALYTICS_VERSION = receipt.get('ultralytics_version', '8.4.250')
%pip install -q ultralytics=={ULTRALYTICS_VERSION}
"""),
    md("""
## 5. Training under a hard budget

One seed, `time=max_hours` as the hard GPU cap, early stopping (`patience`). Manual stop criteria: stop at once if the validation mAP50 is still under 0.05 after 10 epochs, or if a class is absent from the predictions. The train list repeats rare-class files (repeat-factor sampling); valid is never repeated.
"""),
    code(TRAIN),
    md("## 6. Predictions on the validation split only"),
    code(RECORDS),
    md("""
## 7. Exploratory report

Printed with an EXPLORATORY banner and saved to `exploratory_report.json`. The confidence is picked on this same valid split, so it is not a frozen operating point.
"""),
    code(REPORT),
    md("""
## 8. Handoff

Keep the report, the receipt and the bundle digest. Do not export the checkpoint to MS04, do not compare it with the frozen PatchCore models, do not quote its numbers as performance. The qualification still needs the independent webcam valid and test sets and its own signed receipt.
"""),
]

TEMPLATE_BODY = {
    "decision": "NO-GO", "class_map": ["Bolt", "Nut", "Screw", "Washer"], "stage": "exploratory", "qualification": False,
    "exploratory_training_authorized": "PENDING: only the project owner can authorise a run",
    "source_rights_review": "PENDING: written rights statement for every admitted source",
    "bolt_screw_spot_check": "PENDING: needed when roboflow_mechanical_fasteners is admitted (CVAT project 20)",
    "ultralytics_license_review": "PENDING: AGPL-3.0 accepted for this academic exploration",
    "washer_strategy_review": "PENDING",
    "commercial_use": False, "non_commercial_sources": [], "sources_admitted": [],
    "washer_balance": {"threshold": 0.3, "max_repeat": 3},
    "weights": "yolo26n.pt", "ultralytics_version": "8.4.250", "imgsz": 640, "epochs": 60, "patience": 15,
    "max_hours": 1.5, "approved_bundle_sha256": None, "assignments_sha256": None, "groups_sha256": None,
    "note": "Template only. Exploration, not qualification: no GO without the written evidence of each gate.",
}  # fmt: skip


def build(out_dir: Path) -> list[dict]:
    eval_source = (HERE / "yolo_eval.py").read_text(encoding="utf-8")
    balance_source = (HERE / "class_balance.py").read_text(encoding="utf-8")
    cells = []
    for cell in CELLS:
        if cell == "EVAL":
            cell = code("%%writefile /content/yolo_eval.py\n" + eval_source)
        elif cell == "BALANCE":
            cell = code("%%writefile /content/class_balance.py\n" + balance_source)
        cells.append(cell)
    for cell in cells:
        if cell["cell_type"] == "code":
            source = "".join(cell["source"])
            if source.startswith("%%writefile"):
                source = source.split("\n", 1)[1]
            compile(re.sub(r"^%pip.*$", "pass", source, flags=re.M), "cell", "exec")
    notebook = {"cells": cells, "nbformat": 4, "nbformat_minor": 5,
                "metadata": {"colab": {"name": "L15C-YOLO26n-exploratory.ipynb", "provenance": []}, "accelerator": "GPU",
                             "kernelspec": {"display_name": "Python 3", "language": "python", "name": "python3"}}}  # fmt: skip
    (out_dir / NAME).write_text(json.dumps(notebook, indent=1, ensure_ascii=False), encoding="utf-8")
    (out_dir / TEMPLATE).write_text(json.dumps(TEMPLATE_BODY, indent=1) + "\n", encoding="utf-8")
    return cells


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--out-dir", type=Path, required=True)
    args = parser.parse_args()
    cells = build(args.out_dir)
    print("cells", len(cells), "outputs", sum(1 for c in cells if c.get("outputs")))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
