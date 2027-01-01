# L15C.2 on this machine: local CPU training (prepared 2026-12-22, nothing trained)

Replaces the Colab route for the exploration (the Colab notebook and ZIP stay as they were, unused). Same bundle (2,809 images: 2,313 train, 496 valid, no test, ZIP SHA-256 `a5aa201a...b672`), same receipt gates, same conditions: **no training until a person signs the gates**. Qualification conditions are unchanged ([l15c2-exploratory-runbook.md](l15c2-exploratory-runbook.md)).

## Hardware and decision

| Item | Measured |
|---|---|
| CPU | Intel Core i7-1365U, 10 cores, 12 threads |
| RAM | 31.6 GB total; 7.8 GB free at the last check (Docker holds about 12 GB across 40 containers, Ollama has no model loaded) |
| GPU | Intel Iris Xe Graphics, driver 32.0.101.7088; no NVIDIA GPU |

**XPU: not tried, CPU retained.** PyTorch's Intel GPU pages list Arc A and B series and Core Ultra graphics as verified hardware, not Iris Xe, and validate Windows against a newer driver (32.0.101.9175 for 2.16) ([PyTorch XPU guide](https://docs.pytorch.org/docs/stable/notes/get_start_xpu.md), [Intel prerequisites](https://www.intel.com/content/www/us/en/developer/articles/tool/pytorch-prerequisites-for-intel-gpu/2-16.html)). In the installed build `torch.xpu.is_available()` is False. No CUDA, no experimental install.

Environment `.venv-train` (git-ignored, made with `uv`): torch 2.16.0+cpu, ultralytics 8.4.250 (AGPL-3.0, see [l15c-yolo-license.md](l15c-yolo-license.md)), OpenVINO 2026.5.1, MLflow 3.19.0, psutil. Imports verified; no model was run.

## What was built (`local_train.py`, `exploratory_preflight.py --local`, 18 tests)

- **Gate**: `benchmark` and `train` do nothing without `--execute`, and with it only if the local preflight is ready (every gate GO written by a person, bundle digest and partitions verified, `compute = local_cpu`, `imgsz <= 640`, `batch <= 16`, `max_hours` set and at most 48) and at least 8 GB of RAM is free. Run today without `--execute`, `plan` printed the CPU configuration and refused for the right reasons: five unsigned gates, no budget, RAM 7.8 GB.
- **Configuration**: imgsz 416, batch 4, workers 2, device cpu, 30 epochs, patience 10, seed 42, repeat-factor train list for Washer (2,526 entries, Washer images 200 to 377), valid never repeated, `save_period=1`.
- **Benchmark**: one epoch on 10 % of the train list, reports seconds, peak memory and torch/XPU status; `estimate --seconds S --images N` turns it into minutes per epoch, total hours and a suggested `max_hours` (+15 %). Nobody can quote a duration before this run: it is the measurement that sets the budget.
- **Tracking and resume**: MLflow in a local SQLite store under `runs/l15c2/mlflow` (MLflow 3.19 refuses the old file store; the MS04 tracking server is not touched); a checkpoint every epoch plus last.pt and best.pt; running `train` again resumes from last.pt.
- **OpenVINO**: `export-openvino --run runs/l15c2/exploratory-cpu [--int8]` after training (INT8 uses the valid images for calibration); not run, there are no weights.

## Resources

`local_train.py resources` reads RAM, `docker stats` and `ollama ps` and **changes nothing**. Today: 7.8 GB free, Docker 12.1 GB (anomalib studios 4.2 GB, CVAT stack about 4.7 GB), Ollama idle (48 MB). A yolo26n run at imgsz 416 and batch 4 should need a few GB, but the tool keeps an 8 GB margin until the benchmark gives the real peak. To free memory without touching the isolated stack: stop the two anomalib studios or the CVAT stack when no review is in progress, and `ollama stop <model>` if a model is loaded. Do not start the MS06 assistant during a run. Leave the other projects running unless you decide otherwise.

## Procedure

1. `.venv-train/Scripts/python.exe services/ms02-computer-vision/tools/local_train.py resources`
2. `draft-receipt --draft datasets/external/_exploratory/qualification.draft.json --out datasets/external/_exploratory/qualification.local.draft.json` (done; copy to `qualification.local.json`, sign the same six gates, leave `max_hours` empty for now).
3. Benchmark (only after your authorisation): `local_train.py benchmark --receipt ...qualification.local.json --bundle-zip ...bundle.zip --bundle-dir ...\_exploratory\bundle --spot-report evidence/ms02-l15c/spot-check/report.json --execute` (the benchmark itself is gated on a budget, so set a provisional `max_hours` such as 1 for it).
4. `estimate`, set the real `max_hours` and epochs in the receipt, then `local_train.py train ... --execute`; resume after an interruption by running the same command.
5. After: `export-openvino`, then compare the exploratory report with the exploratory criteria only; nothing goes to MS04 and nothing is a performance claim.

## Second pass (2026-12-22): hardening before any run

- **Memory**: the two Anomalib Studio containers (`anomalib-studio-cpu`, `vq360-l15c-anomalib-studio`) were **stopped, not removed** (volumes and data untouched; both have `restart: unless-stopped`, so `docker start <name>` or a Docker restart brings them back). CVAT and every other project were left running. Free RAM went from 5 to 7.8 GB right after, then 9.4 GB (the Docker VM gives memory back slowly). **The 15 GB target is not reached**: the rest is outside this project (a MaintiDoc Python process of 2.5 GB, an Ollama `llama-server` of 3.1 GB loaded by it, the editor and the browser). Reaching 15 GB means closing those or capping the Docker VM in `.wslconfig`; both are yours to decide.
- **Unpacked folder = qualified ZIP**: `local_train.py` compares every file of `datasets/external/_exploratory/bundle` with the ZIP (names and SHA-256, nothing extra, nothing missing) and refuses otherwise. Checked on the real folder: identical.
- **Benchmark and train are apart**: `runs/l15c2/benchmark/` and `runs/l15c2/train/`, each with its lists, data file, run folder, ledger and results; resuming applies only to its own folder.
- **Representative benchmark**: a deterministic subset with at least 20 train and 10 valid images per class. Real plan: 257 train entries (Bolt 88, Nut 66, Screw 75, Washer 40 images) and 50 valid images, all four classes present. Train run: 2,526 entries, 496 valid.
- **Measures kept apart**: callbacks time training and validation separately; a sampler sums the memory of the process **and its data-loader children** every 2 s; results in `benchmark_result.json` (`train_seconds`, `val_seconds`, `peak_tree_rss_gb`).
- **Time budget across resumes**: a ledger counts the seconds of every segment; an epoch-end callback stops the run when the receipt's `max_hours` is used, and a spent budget refuses to restart. Ultralytics' own `time` argument is not relied on because it does not survive a resume.
- **Resume compatibility**: a fingerprint (train list SHA-256, receipt SHA-256, imgsz, batch, workers, seed, device, torch and ultralytics versions) is stored at the first start; a resume is refused if any of it, or the checkpoint's own imgsz, batch or seed, differs.
- **Curves and confusion matrix**: `plots=True` (results.png, results.csv, confusion_matrix.png, normalised matrix, PR curves).
- **INT8 calibration from train only**: `calibration_train.txt` (12 % of train, at least 20 images per class) and `calibration.yaml` with train and val both pointing to it; `export-openvino --int8 --bundle-dir ...` refuses any image that is not under `train/images`.
- **MLflow**: self-test run for real (parameter, metric, artifact written and read back from the SQLite store and the artifact folder). It found that MLflow 3.19 rejects the legacy file store and that metric names with brackets are refused: Ultralytics' own callback strips them, and the tool now uses SQLite with an artifact folder inside `runs/`.
- **Frozen environment**: `services/ms02-computer-vision/requirements-train.lock` (107 packages, torch 2.16.0+cpu, ultralytics 8.4.250, openvino 2026.5.1, mlflow 3.19.0); `local_train.py env-check --lock ...` compares it with what is installed (identical today).

Final commands (nothing below has been run on the real data for training; the first two are read-only):

```
PY=.venv-train/Scripts/python.exe; LT=services/ms02-computer-vision/tools/local_train.py; E=datasets/external/_exploratory
$PY $LT env-check --lock services/ms02-computer-vision/requirements-train.lock
$PY $LT resources
$PY $LT benchmark --receipt $E/qualification.local.json --bundle-zip $E/bundle.zip --bundle-dir $E/bundle --spot-report evidence/ms02-l15c/spot-check/report.json --execute
$PY $LT estimate --seconds <train_seconds + val_seconds of the benchmark> --images <train entries of the benchmark>
$PY $LT train --receipt $E/qualification.local.json --bundle-zip $E/bundle.zip --bundle-dir $E/bundle --spot-report evidence/ms02-l15c/spot-check/report.json --execute
$PY $LT export-openvino --run runs/l15c2/train/run --bundle-dir $E/bundle [--int8]
```

Remaining human validations (unchanged; the tool refuses until they are written): `exploratory_training_authorized`, `source_rights_review`, `bolt_screw_spot_check` (CVAT project 20, two reviewers, PASS report), `ultralytics_license_review`, `washer_strategy_review`, then `decision` = GO; plus a provisional `max_hours` for the benchmark and the final one from its estimate.

## Third pass: launch blockers fixed, benchmark ready but NOT run (2026-12-22)

**Why the benchmark did not run.** The instruction was to run it only after the human validations are really done. They are not: the local receipt has every gate PENDING and the blind review in CVAT project 20 still has **0 of 60 boxes decided** in both tasks. The tool therefore refuses (`plan` lists exactly those gates). Nothing was signed on your behalf.

**Evidence already on file** (not redone): dataset licences and their rights decisions in [l15c1-new-sources.md](l15c1-new-sources.md) (Mendeley CC BY 4.0; mechanical fasteners CC BY 4.0 declared by the uploader, image rights unverifiable; MVTec CC BY-NC-SA 4.0, academic purpose recorded); YOLO code and weights in [l15c-yolo-license.md](l15c-yolo-license.md) (ultralytics 8.4.250 metadata and licence file read from the wheel: AGPL-3.0; pretrained YOLO26 weights AGPL-3.0 per the Ultralytics pages; `yolo26n.pt` itself is downloaded by Ultralytics at the first run, so its licence file is not on disk yet; MVTec-derived weights stay non-commercial).

**Washer rebalancing and validation, measured on the real plan** (train 2,313 images, list 2,521 entries):

| | Unique train images | In the train list |
|---|---|---|
| Washer images | 200 | 378 (15.0 % of the list, against 8.6 % of the images) |
| Washer boxes | 200 | 378 |
| Bolt / Nut / Screw boxes | 1,524 / 977 / 1,708 | 1,524 / 1,016 / 1,731 |

Longest repeat: 2. Every entry is a train file (no `valid` path in the list; a repeated line is the same file, no group leaves its split). Validation: 496 images, 328 / 541 / 1,056 / 43 boxes, **0 files altered** (digest of every valid image in the working view and in the qualified folder equals the bundle manifest), the data file points `val` at `valid/images` and the repeat module never sees the valid list.

**Three launch blockers corrected**
1. **Dataset cache**: Ultralytics writes `labels.cache` next to the labels, which would modify the qualified folder and break its match with the ZIP. Training now reads a hard-linked working view (`runs/l15c2/<benchmark|train>/dataset`), so caches land there; the qualified folder is verified against the ZIP before every start. Tested by writing a cache into the view.
2. **Memory during the run**: a watcher thread (every 2 s) stops the trainer, mid-epoch, if free system RAM falls under 2 GB (`min_free_gb`) or the process tree (workers included) exceeds 6 GB (`max_rss_gb`); the reason is written in the result file. Both limits can be set in the receipt.
3. **Time budget**: the same watcher checks the ledger every 2 s, not only at epoch end, and stops the run as soon as `max_hours` is used. 3 new tests (`guard_reason`, the view, the cache).

**Receipt prepared**: `datasets/external/_exploratory/qualification.local.json` (CPU configuration, **`max_hours = 2` provisional, for the one-epoch benchmark only**, every gate still PENDING).

**What you must do** (nobody else can)
1. **CVAT, project 20** (http://localhost:8088, account `vq-reviewer`, password in `..\cvat-v2.86.0\.vq-state\vq-reviewer-password`, outside the repository). Task **126** is for reviewer 1, task **127** for reviewer 2, who must work alone and should use **their own CVAT account** (create it in CVAT's admin page and assign it to task 127; today only `vq-reviewer` exists). In your task: Jobs, open the job; for each of the 60 images click the box, set the attribute `decision` (bolt, screw, nut, washer, unclear, not_a_fastener) by the decision list in the project guide, set `cue`, leave the box as it is, save with Ctrl+S; do not open project 17 and do not talk to the other reviewer before both are done. Use `unclear` when the head cannot be seen: it counts as a disagreement on purpose.
2. Score: `.venv-train\Scripts\python.exe services\ms02-computer-vision\tools\bolt_screw_review.py score --out evidence\ms02-l15c\spot-check --password-file ..\cvat-v2.86.0\.vq-state\vq-reviewer-password` must say `PASS` (at most 3 of 30 off per class). If it says FAIL, tell me: the mechanical fasteners set leaves the bundle (and with it every Washer).
3. In `datasets\external\_exploratory\qualification.local.json` write `GO` yourself in `exploratory_training_authorized`, `source_rights_review`, `bolt_screw_spot_check`, `ultralytics_license_review`, `washer_strategy_review`, then `decision` (the evidence for each is in [l15c2-exploratory-runbook.md](l15c2-exploratory-runbook.md)).
4. Run the benchmark from a Windows PowerShell opened at the repository root (one command, read-only until `--execute`; remove `--execute` to see what it would refuse):

```
& ".\.venv-train\Scripts\python.exe" ".\services\ms02-computer-vision\tools\local_train.py" benchmark --receipt ".\datasets\external\_exploratory\qualification.local.json" --bundle-zip ".\datasets\external\_exploratory\bundle.zip" --bundle-dir ".\datasets\external\_exploratory\bundle" --spot-report ".\evidence\ms02-l15c\spot-check\report.json" --execute
```

It stops by itself at 2 h, if free RAM drops under 2 GB, or if the run's own memory passes 6 GB. When it ends it writes `runs\l15c2\benchmark\benchmark_result.json` (train seconds, validation seconds, peak memory of the process and its workers, metrics in the Ultralytics results folder, MLflow run); then `local_train.py estimate --seconds <train_seconds + val_seconds> --images <benchmark train entries>` gives the full-run duration. The 30 epochs are **not** started by this command and need your decision on that result. Today `resources` shows about 9 GB free; the guard only needs 2 GB above what the run itself uses, and nothing else is stopped for it.
