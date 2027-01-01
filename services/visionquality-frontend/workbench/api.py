"""Run the existing Pandera, DVC and PatchCore tasks in the isolated workbench."""

import hashlib
import io
import json
import os
import re
import sqlite3
import stat
import subprocess
import sys
import zipfile
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager, closing
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Lock
from typing import Annotated, Literal
from urllib.error import HTTPError
from urllib.request import HTTPRedirectHandler, ProxyHandler, build_opener
from urllib.request import Request as URLRequest

from fastapi import Depends, FastAPI, HTTPException, Query, Request
from PIL import Image
from pydantic import BaseModel, ConfigDict, Field
from starlette.concurrency import run_in_threadpool
from vq360_jwt_contract import Audience, InvalidAccessToken, PrincipalType
from vq360_jwt_contract.jwks import TokenVerifier


def configured(name, default, low, high):
    """Read an operator limit and refuse values outside the ceilings that the pipeline can honour."""
    value = int(os.environ.get(name, default))
    if not low <= value <= high:
        raise RuntimeError(f"{name} must be between {low} and {high}")
    return value


VERSION = re.compile(r"[a-f0-9]{64}")
FILE = re.compile(r"(?:train|validation|evaluation)/[a-z0-9][a-z0-9_-]{0,39}/[A-Za-z0-9_-]+\.(?i:png|jpe?g)")
MAX_ZIP = configured("STUDIO_MAX_ZIP_MIB", 7, 1, 64) * 1024**2
MAX_FILES = configured("STUDIO_MAX_FILES", 120, 4, 500)
MAX_IMAGE = configured("STUDIO_MAX_IMAGE_MIB", 8, 1, 8) * 1024**2
MAX_TOTAL = configured("STUDIO_MAX_TOTAL_MIB", 72, 8, 512) * 1024**2
MAX_DIMENSION, MAX_PIXELS = 4096, 4_194_304
STATE = Path("/work/state")
EXCLUSIONS = "/run/qualification/exclusions"
BACKBONE = "/run/qualification/backbone"
REGISTRY = "/governance/registry.db"
FROZEN = {"bottle", "metal_nut", "screw"}
PRODUCT = Annotated[str, Query(pattern=r"^[a-z0-9][a-z0-9_-]{0,39}$")]
LICENSE = Annotated[str, Query(min_length=2, max_length=120)]


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *_args, **_kwargs):
        return None


class Training(BaseModel):
    model_config = ConfigDict(extra="forbid")
    release: str = Field(pattern=r"^[a-f0-9]{64}$")
    size: Literal[128, 256] = 128
    seed: int = Field(default=42, ge=0, le=2**32 - 1)
    batch_size: int = Field(default=4, ge=1, le=16)
    coreset_sampling_ratio: float = Field(default=.01, ge=.005, le=.1)


def command(args, *, cwd=None, deadline=120, clean_python=False):
    env = {**os.environ, "PYTHONPATH": ""} if clean_python else os.environ
    return subprocess.run(args, cwd=cwd, env=env, check=True, capture_output=True, text=True, timeout=deadline).stdout


def metadata(folder):
    manifest = json.loads((folder / "manifest.json").read_bytes())
    pointer = re.search(r"md5: ([a-f0-9]{32}\.dir)", (folder / "data.dvc").read_text())
    if pointer is None:
        raise ValueError("Missing DVC directory pointer")
    return {"version": folder.name, "product": manifest["product"], "origin": manifest["origin"],
            "license": manifest["license"], "splits": dict(Counter(item["split"] for item in manifest["images"])),
            "dvc": pointer[1], "validation": "pandera_passed"}


class Rejected(ValueError):
    """A release refused for a reason the operator can act on."""

    def __init__(self, code):
        super().__init__(code)
        self.code = code


def jpeg_to_png(raw):
    """Decode one JPEG and re-encode its pixels losslessly; metadata is dropped."""
    try:
        with Image.open(io.BytesIO(raw), formats=("JPEG",)) as image:
            width, height = image.size
            if max(width, height) > MAX_DIMENSION or width * height > MAX_PIXELS:
                raise Rejected("image_dimensions")
            image.load()
            converted = image.convert("L" if image.mode == "L" else "RGB")
    except Rejected:
        raise
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError):
        raise Rejected("image_decode") from None
    output = io.BytesIO()
    converted.save(output, "PNG")
    if output.tell() > MAX_IMAGE:
        raise Rejected("image_too_large")
    return output.getvalue()


def extract(payload, destination):
    with zipfile.ZipFile(io.BytesIO(payload)) as archive:
        entries = sorted((item for item in archive.infolist() if not item.is_dir()), key=lambda item: item.filename)
        if not 4 <= len(entries) <= MAX_FILES or sum(item.file_size for item in entries) > MAX_TOTAL:
            raise Rejected("archive_limits")
        written = set()
        for item in entries:
            mode = stat.S_IFMT(item.external_attr >> 16)
            if (not FILE.fullmatch(item.filename) or mode not in {0, stat.S_IFREG}
                    or not 0 < item.file_size <= MAX_IMAGE or item.flag_bits & 1):
                raise Rejected("unexpected_member")
            name = str(Path(item.filename).with_suffix(".png"))  # JPEG members are stored as PNG
            if name in written:
                raise Rejected("duplicate_member")
            written.add(name)
            file = destination / name
            file.parent.mkdir(parents=True, exist_ok=True)
            with archive.open(item) as source:
                raw = source.read(item.file_size + 1)
            if len(raw) > item.file_size:
                raise Rejected("unexpected_member")
            with file.open("xb") as target:
                target.write(raw if raw.startswith(b"\x89PNG\r\n\x1a\n") else jpeg_to_png(raw))


def stage(owner, payload, product, origin, license_id):
    target = owner / "releases"
    target.mkdir(parents=True, exist_ok=True)
    if len(list(target.iterdir())) >= 12:
        raise ValueError("Release quota reached")
    with TemporaryDirectory(dir=owner) as scratch:
        session = Path(scratch)
        raw, releases = session / "source", session / "staging"
        raw.mkdir()
        releases.mkdir()
        extract(payload, raw)
        digest = command(["/opt/data/bin/python", "/work/custom_release.py", str(raw), str(releases), "--product",
                          product, "--origin", origin, "--license", license_id, "--exclusions", EXCLUSIONS],
                         clean_python=True).strip()
        if not VERSION.fullmatch(digest):
            raise ValueError("Invalid release digest")
        dest = target / digest
        if dest.exists():
            return metadata(dest)
        release = releases / digest
        dvc = ["/opt/dvc/bin/python", "-m", "dvc"]
        for step in (("init", "--no-scm"), ("add", "data", "--no-relink")):
            command([*dvc, *step], cwd=release, clean_python=True)
        if json.loads(command([*dvc, "status", "--json"], cwd=release, clean_python=True)):
            raise ValueError("DVC validation failed")
        preview = metadata(release)
        release.rename(dest)
        return preview


def set_state(path, data):
    pending = path.with_suffix(".tmp")
    pending.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    pending.replace(path)


def train(job, state, release):
    status = job / "status.json"
    phase = "training"
    try:
        set_state(status, {**state, "status": phase})
        configuration = job / "configuration.json"
        configuration.write_text(json.dumps(state["configuration"]), encoding="utf-8")
        if not (job / "receipt.json").is_file():
            command([sys.executable, "/work/train_product.py", "--release", str(release), "--output", str(job),
                     "--exclusions", EXCLUSIONS, "--backbone", BACKBONE, "--config", str(configuration)], deadline=900)
        phase = "registration"
        set_state(status, {**state, "status": phase})
        registration = command([sys.executable, "-m", "ms04_registry.enroll_product", "--mlflow", "http://mlflow:5000",
                                "--database", REGISTRY, "--output", str(job), "--qualification"])
        receipt = json.loads((job / "receipt.json").read_bytes())
        set_state(status, {**state, "status": "succeeded", "registration": registration.strip(),
                           "metrics": receipt["metrics"], "model_sha256": receipt["model_sha256"]})
    except (OSError, ValueError, KeyError, subprocess.SubprocessError):
        set_state(status, {**state, "status": "failed", "failed_phase": phase})


def create_app():
    issuer = os.environ["STUDIO_ISSUER"]
    auth = "http://ms07-auth:8000"
    verifiers = {audience: TokenVerifier(issuer, f"{auth}/.well-known/jwks.json", audience)
                 for audience in (Audience.AUTH, Audience.DATASETS, Audience.MODELS)}
    opener = build_opener(ProxyHandler({}), NoRedirect())
    lock = Lock()
    imports = Lock()
    running = None

    @asynccontextmanager
    async def lifespan(_application):
        for file in STATE.glob("*/jobs/*/status.json"):
            previous = json.loads(file.read_bytes())
            if previous["status"] in {"queued", "training", "registration"}:
                set_state(file, {**previous, "status": "interrupted"})
        with ThreadPoolExecutor(max_workers=1) as executor:
            app.state.worker = executor
            yield

    app = FastAPI(lifespan=lifespan, title="VisionQuality Studio Workbench", redoc_url=None)

    def protected(audience, permission):
        def authorize(request: Request):
            try:
                business = request.headers.get("Authorization", "")
                own = request.headers.get("X-MS07-Authorization", "")
                if not all(value.startswith("Bearer ") and len(value) <= 8192 for value in (business, own)):
                    raise InvalidAccessToken("Required bearer")
                principal = verifiers[audience].verify(business[7:])
                identity = verifiers[Audience.AUTH].verify(own[7:])
            except InvalidAccessToken:
                raise HTTPException(401, "invalid_access_token") from None
            if (principal.subject != identity.subject or principal.kind != PrincipalType.USER
                    or identity.kind != PrincipalType.USER or permission not in principal.permissions):
                raise HTTPException(403, "insufficient_permissions")
            try:
                req = URLRequest(f"{auth}/v1/auth/profile", headers={"Authorization": own})
                with opener.open(req, timeout=4) as response:
                    profile = json.loads(response.read(16_384))
                if permission not in profile["permissions"] or profile["account"]["id"] != str(principal.subject):
                    raise HTTPException(403, "insufficient_permissions")
            except (OSError, ValueError, KeyError) as failure:
                if isinstance(failure, HTTPError) and failure.code in {401, 403}:
                    raise HTTPException(failure.code, "inactive_session") from None
                raise HTTPException(503, "session_authority_unavailable") from None
            owner = STATE / str(principal.subject)
            owner.mkdir(exist_ok=True)
            return owner

        return Depends(authorize)

    data_read = protected(Audience.DATASETS, "datasets:read")
    data_write = protected(Audience.DATASETS, "datasets:write")
    model_write = protected(Audience.MODELS, "models:write")

    @app.get("/health/ready")
    def ready():
        return {"status": "ok"}

    @app.get("/v1/limits")
    def limits(_owner=data_read):
        return {"archive_bytes": MAX_ZIP, "max_files": MAX_FILES, "image_bytes": MAX_IMAGE, "total_bytes": MAX_TOTAL,
                "max_dimension": MAX_DIMENSION, "max_pixels": MAX_PIXELS, "formats": ["png", "jpeg"],
                "jpeg": "converted_to_png"}

    @app.get("/v1/releases")
    def releases(owner=data_read):
        return [metadata(path) for path in sorted((owner / "releases").glob("*")) if VERSION.fullmatch(path.name)]

    @app.post("/v1/releases", status_code=201)
    async def upload(request: Request, product: PRODUCT, license_id: LICENSE,
                     origin: Literal["custom", "synthetic"] = "custom", owner=data_write):
        if request.headers.get("content-type") != "application/zip":
            raise HTTPException(415, "zip_required")
        payload = bytearray()
        async for chunk in request.stream():
            if len(payload) + len(chunk) > MAX_ZIP:
                raise HTTPException(413, "archive_too_large")
            payload.extend(chunk)
        if not imports.acquire(blocking=False):
            raise HTTPException(409, "intake_busy")
        try:
            return await run_in_threadpool(stage, owner, payload, product, origin, license_id)
        except Rejected as reason:
            raise HTTPException(422, reason.code) from None
        except (OSError, ValueError, RuntimeError, zipfile.BadZipFile, subprocess.SubprocessError):
            raise HTTPException(422, "release_validation_failed") from None
        finally:
            imports.release()

    @app.get("/v1/trainings")
    def trainings(owner=model_write):
        return [json.loads(path.read_bytes()) for path in sorted((owner / "jobs").glob("*/status.json"))]

    @app.post("/v1/trainings", status_code=202)
    def start(body: Training, owner=model_write):
        nonlocal running
        release = owner / "releases" / body.release
        if not (release / "data.dvc").exists():
            raise HTTPException(404, "validated_release_required")
        product = metadata(release)["product"]
        with closing(sqlite3.connect(f"file:{REGISTRY}?mode=ro", uri=True)) as db:
            policy = db.execute("SELECT mode FROM products WHERE code=?", (product,)).fetchone()
        if product in FROZEN or policy != ("experimental",):
            raise HTTPException(422, "new_catalogue_product_required")
        state = body.model_dump()
        config = {key: value for key, value in state.items() if key != "release"}
        job_id = hashlib.sha256(json.dumps(state, sort_keys=True).encode()).hexdigest()
        job = owner / "jobs" / job_id
        with lock:
            if (job / "status.json").is_file():
                old = json.loads((job / "status.json").read_bytes())
                if old["status"] not in {"interrupted", "failed"}:
                    return old
            if running is not None and not running.done():
                raise HTTPException(409, "training_busy")
            if not job.exists() and len(list(job.parent.glob("*"))) >= 12:
                raise HTTPException(409, "training_quota_reached")
            job.mkdir(parents=True, exist_ok=True)
            queued = {"id": job_id, "product": product, "release": body.release, "configuration": config,
                      "status": "queued"}
            set_state(job / "status.json", queued)
            running = app.state.worker.submit(train, job, queued, release)
            return queued

    return app
