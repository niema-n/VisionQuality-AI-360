"""Normalize bounded image uploads and extract text from supplied documents."""

import base64
import hashlib
import io
import logging
import os
import re
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

from PIL import Image, ImageOps

from .contracts import Problem

MAX_IMAGE = 1024 * 1024
MAX_DOCUMENT = 256 * 1024
MAX_TEXT = 5000
PDF_TIMEOUT_S = 5
logger = logging.getLogger("ms06.documents")


class DocumentBusy(Exception):
    """The PDF reader sandbox ran out of time, CPU or memory: the document is not necessarily invalid, retry later."""


@dataclass(frozen=True)
class Prepared:
    digest: str
    visual: str | None = None
    png: bytes | None = None
    text: str | None = None


def prepare(attachment):
    try:
        raw = base64.b64decode(attachment.content_base64, validate=True)
    except ValueError:
        raise Problem(422, "invalid_attachment_encoding") from None
    digest = hashlib.sha256(raw).hexdigest()
    if attachment.media_type.startswith("image/"):
        if not raw or len(raw) > MAX_IMAGE:
            raise Problem(413, "attachment_too_large")
        return normalize_image(raw, digest, attachment.media_type)
    if not raw or len(raw) > MAX_DOCUMENT:
        raise Problem(413, "attachment_too_large")
    try:
        text = extract_pdf(raw) if attachment.media_type == "application/pdf" else raw.decode("utf-8")
    except DocumentBusy:
        raise Problem(503, "document_busy") from None
    except (UnicodeError, OSError, subprocess.SubprocessError):
        raise Problem(422, "unreadable_document") from None
    if not text.strip() or "\x00" in text:
        raise Problem(422, "unreadable_document")
    return Prepared(digest, text=text[:MAX_TEXT])


def normalize_image(raw, digest, media_type):
    kind = "PNG" if media_type == "image/png" else "JPEG"
    try:
        with Image.open(io.BytesIO(raw), formats=(kind,)) as original:
            width, height = original.size
            if max(width, height) > 2048 or width * height > 2_097_152 or getattr(original, "n_frames", 1) != 1:
                raise Problem(413, "image_dimensions_exceeded")
            image = ImageOps.exif_transpose(original)
            image = image.convert("L" if image.mode == "L" else "RGB")
            image.info.clear()
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError):
        raise Problem(422, "invalid_image") from None
    png = io.BytesIO()
    image.save(png, "PNG")
    image.thumbnail((512, 512))
    visual = io.BytesIO()
    image.save(visual, "PNG")
    return Prepared(digest, base64.b64encode(visual.getvalue()).decode(), png.getvalue())


def extract_pdf(raw):
    if not raw.startswith(b"%PDF-"):
        raise UnicodeError("Expected PDF")
    environment = {"PYTHONUTF8": "1"}
    if "SYSTEMROOT" in os.environ:
        environment["SYSTEMROOT"] = os.environ["SYSTEMROOT"]
    parser = Path(__file__).with_name("pdf_text.py")
    try:
        result = subprocess.run([sys.executable, str(parser)], input=raw, capture_output=True, check=False,
                                timeout=PDF_TIMEOUT_S, env=environment)
    except subprocess.TimeoutExpired:
        logger.warning("pdf_reader_timeout seconds=%s", PDF_TIMEOUT_S)
        raise DocumentBusy from None
    if result.returncode == 0:
        return result.stdout.decode("utf-8")
    lines = result.stderr.decode("utf-8", "replace").strip().splitlines()
    tail = re.sub(r"[^ -~]", "?", lines[-1] if lines else "")[:120]  # last line, printable ASCII only
    # Killed by a signal (CPU limit) or out of memory: a resource problem, not a bad file.
    resource = result.returncode < 0 or "MemoryError" in tail
    reason = "resource" if resource else "invalid"
    logger.warning("pdf_reader_failed code=%s reason=%s detail=%s", result.returncode, reason, tail)
    if resource:
        raise DocumentBusy
    raise subprocess.CalledProcessError(result.returncode, "pdf_text")
