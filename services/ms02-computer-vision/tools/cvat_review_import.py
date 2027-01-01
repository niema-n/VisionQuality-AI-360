"""Load ARG_FIXINGS_3 v4 into a local CVAT Community instance for human review.

Standard library only, plain HTTP to a loopback CVAT. Creates one project holding:

* the full 274-image YOLO dataset (train/valid/test as three tasks, annotations imported),
* a review task for the 62 empty-label images,
* a review task for the images that appear in the 20 near-duplicate candidate pairs.

Nothing is read from or written to the source dataset; review tasks copy images into CVAT storage.
The CVAT password is read from a file and never printed.
"""

from __future__ import annotations

import argparse
import csv
import json
import mimetypes
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
import zipfile
from pathlib import Path

FORMAT = "Ultralytics YOLO Detection 1.0"
LABELS = ["Bolt", "Nut", "Screw", "Washer"]


class Cvat:
    def __init__(self, origin: str, username: str, password: str):
        self.origin = origin.rstrip("/")
        self.opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        self.token = self.call("POST", "/api/auth/login", {"username": username, "password": password})["key"]

    def call(self, method, path, body=None, *, multipart=None, extra_headers=None):
        headers = dict(extra_headers or {})
        data = None
        if self.__dict__.get("token"):
            headers["Authorization"] = "Token " + self.token
        if multipart is not None:
            boundary = uuid.uuid4().hex
            data = encode_multipart(boundary, multipart)
            headers["Content-Type"] = "multipart/form-data; boundary=" + boundary
        elif body is not None:
            data = json.dumps(body).encode()
            headers["Content-Type"] = "application/json"
        request = urllib.request.Request(self.origin + path, data=data, headers=headers, method=method)
        try:
            with self.opener.open(request, timeout=600) as response:
                raw = response.read()
                return json.loads(raw) if raw.startswith(b"{") else {}
        except urllib.error.HTTPError as error:
            raise RuntimeError(f"{method} {path} -> {error.code}: {error.read()[:400]!r}") from None

    def wait(self, rq_id: str, label: str):
        failures = 0
        for _ in range(600):
            try:
                state = self.call("GET", f"/api/requests/{rq_id}")
                failures = 0
            except RuntimeError as error:  # a proxy that is restarting answers 404, 502, 503 or 504 for a moment
                failures += 1
                if failures > 40 or not any(f" {code}:" in str(error) for code in (404, 502, 503, 504)):
                    raise
                time.sleep(3)
                continue
            if state.get("status") == "finished":
                return state
            if state.get("status") == "failed":
                raise RuntimeError(f"{label} failed: {state.get('message')}")
            time.sleep(2)
        raise TimeoutError(label)


def encode_multipart(boundary: str, fields: list[tuple]) -> bytes:
    out = bytearray()
    for name, value, filename in fields:
        out += f"--{boundary}\r\n".encode()
        if filename is None:
            out += f'Content-Disposition: form-data; name="{name}"\r\n\r\n'.encode() + str(value).encode() + b"\r\n"
        else:
            kind = mimetypes.guess_type(filename)[0] or "application/octet-stream"
            out += (f'Content-Disposition: form-data; name="{name}"; filename="{filename}"\r\n'
                    f"Content-Type: {kind}\r\n\r\n").encode() + value + b"\r\n"
    return bytes(out + f"--{boundary}--\r\n".encode())


def zip_dataset(source: Path, target: Path) -> None:
    """Archive a copy of the dataset whose data.yaml uses archive-relative paths (CVAT rejects `../`)."""
    config = ("train: train/images\nval: valid/images\ntest: test/images\n\n"
              f"names: {LABELS}\n")
    with zipfile.ZipFile(target, "w", zipfile.ZIP_STORED) as archive:
        archive.writestr("data.yaml", config)
        for split in ("train", "valid", "test"):
            for path in sorted((source / split).rglob("*")):
                if path.is_file():
                    archive.write(path, path.relative_to(source).as_posix())


BATCH_BYTES = 100 * 1024 * 1024


def batches(images: list[Path], limit: int = BATCH_BYTES) -> list[list[Path]]:
    """Consecutive groups of images whose total size stays under the limit (one image is never split)."""
    groups, current, size = [], [], 0
    for path in images:
        weight = path.stat().st_size
        if current and size + weight > limit:
            groups.append(current)
            current, size = [], 0
        current.append(path)
        size += weight
    return groups + ([current] if current else [])


def create_task(cvat: Cvat, project: int, name: str, images: list[Path], batch_bytes: int = BATCH_BYTES) -> int:
    task = cvat.call("POST", "/api/tasks", {"name": name, "project_id": project})
    path = f"/api/tasks/{task['id']}/data"
    fields = [("image_quality", 100, None), ("sorting_method", "predefined", None)]
    groups = batches(images, batch_bytes)
    if len(groups) <= 1:
        fields += [(f"client_files[{index}]", p.read_bytes(), p.name) for index, p in enumerate(images)]
        reply = cvat.call("POST", path, multipart=fields)
    else:  # CVAT chunked protocol: start, one request per batch, finish with the task parameters
        cvat.call("POST", path, multipart=[], extra_headers={"Upload-Start": "true"})
        for group in groups:
            files = [(f"client_files[{i}]", p.read_bytes(), p.name) for i, p in enumerate(group)]
            cvat.call("POST", path, multipart=files, extra_headers={"Upload-Multiple": "true"})
        reply = cvat.call("POST", path, multipart=fields, extra_headers={"Upload-Finish": "true"})
    cvat.wait(reply["rq_id"], f"data upload for {name}")
    return task["id"]


def import_labels(cvat: Cvat, task_id: int, labels_for: list[Path], names: list[str], workdir: Path, tag: str) -> None:
    """Import YOLO boxes for the named images into a task through a minimal Ultralytics archive."""
    archive = workdir / f"{tag}.zip"
    with zipfile.ZipFile(archive, "w") as bundle:
        bundle.writestr("data.yaml", f"path: .\ntrain: train.txt\nnames: {names}\n")
        bundle.writestr("train.txt", "".join(f"data/images/train/{p.name}\n" for p in labels_for))
        for path in labels_for:
            label = path.parent.parent / "labels" / (path.stem + ".txt")
            bundle.writestr(f"labels/train/{label.name}", label.read_bytes() if label.exists() else b"")
    reply = cvat.call("POST", f"/api/tasks/{task_id}/annotations?format={urllib.parse.quote(FORMAT)}",
                      multipart=[("annotation_file", archive.read_bytes(), archive.name)])
    if "rq_id" in reply:
        cvat.wait(reply["rq_id"], f"annotation import {tag}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cvat", default="http://localhost:8088")
    parser.add_argument("--username", default="vq-reviewer")
    parser.add_argument("--password-file", type=Path, required=True)
    parser.add_argument("--dataset", type=Path, required=True, help="fasteners-yolo candidate (derived boxes)")
    parser.add_argument("--review", type=Path, required=True, help="evidence/.../arg-fixings-v4-human-review")
    parser.add_argument("--workdir", type=Path, required=True)
    parser.add_argument("--project", type=int, help="reuse this project and skip the full dataset import")
    args = parser.parse_args()
    args.workdir.mkdir(parents=True, exist_ok=True)
    cvat = Cvat(args.cvat, args.username, args.password_file.read_text(encoding="ascii").strip())

    project = args.project
    if project is None:
        project = cvat.call("POST", "/api/projects", {
            "name": "ARG_FIXINGS_3_v4 - human review",
            "labels": [{"name": name} for name in LABELS]})["id"]
        print("project", project)

        # 1. Full dataset: three tasks (one per split) with annotations, via the project import.
        bundle = args.workdir / "arg_fixings_3_v4_yolo26.zip"
        zip_dataset(args.dataset, bundle)
        reply = cvat.call("POST", f"/api/projects/{project}/dataset?format={urllib.parse.quote(FORMAT)}",
                          multipart=[("dataset_file", bundle.read_bytes(), bundle.name)])
        if "rq_id" in reply:
            cvat.wait(reply["rq_id"], "dataset import")
        print("dataset imported")

    # 2. Empty-label review (62 images, expected no boxes) and near-duplicate review.
    def read(name):
        return list(csv.DictReader((args.review / name).open(encoding="utf-8-sig")))

    empty = sorted({args.dataset / row["image"] for row in read("empty-label-review.csv")})
    pairs = read("near-duplicate-review.csv")
    near = sorted({args.dataset / row[side] for row in pairs for side in ("left_image", "right_image")})
    for name, images in (("EMPTY LABELS - adjudication (62)", empty), ("NEAR DUPLICATES - group review", near)):
        task = create_task(cvat, project, name, images)
        import_labels(cvat, task, images, LABELS, args.workdir, f"labels-{task}")
        print("task", task, name, len(images), "images")


if __name__ == "__main__":
    main()
