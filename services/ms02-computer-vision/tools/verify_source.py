"""Verify a manually downloaded external dataset archive and unpack it safely for inspection.

  verify_source.py <source_id> [--archive FILE] [--extract-to DIR]
Checks the SHA-256 and size recorded in external_sources.json (when it lists them), refuses archives with links or
members that leave the target folder, extracts into a NEW empty folder, prints every licence or readme line that
mentions a licence, and runs the taxonomy inventory. Standard library only; nothing is deleted or overwritten.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tarfile
import zipfile
from pathlib import Path, PurePosixPath

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import merge_sources  # noqa: E402


class VerifyError(ValueError):
    """The archive is not what the source definition says, or is unsafe to unpack."""


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def check_fingerprint(archive: Path, expected: dict) -> dict:
    result = {"bytes": archive.stat().st_size, "sha256": sha256(archive)}
    if expected.get("size_bytes") and expected["size_bytes"] != result["bytes"]:
        raise VerifyError(f"size {result['bytes']} differs from the recorded {expected['size_bytes']}")
    if expected.get("sha256") and expected["sha256"] != result["sha256"]:
        raise VerifyError("SHA-256 differs from the recorded value; the file is not the published one")
    return result


def unsafe(name: str) -> bool:
    pure = PurePosixPath(name.replace("\\", "/"))
    return pure.is_absolute() or ".." in pure.parts or (len(name) > 1 and name[1] == ":")


def bsdtar() -> str:
    """libarchive's tar (reads RAR). Windows ships it in System32; GNU tar cannot read RAR."""
    system_tar = Path(os.environ.get("SystemRoot", "C:/Windows")) / "System32" / "tar.exe"
    candidates = [os.environ.get("VQ_BSDTAR", ""), str(system_tar), shutil.which("bsdtar") or ""]
    for candidate in candidates:
        if candidate and Path(candidate).is_file():
            probe = subprocess.run([candidate, "--version"], capture_output=True, text=True, check=False)
            if "bsdtar" in probe.stdout:
                return candidate
    raise VerifyError("no libarchive tar found to read RAR files (set VQ_BSDTAR or install 7-Zip)")


def extract_rar(archive: Path, target: Path) -> int:
    """List first (names and entry types), refuse links and paths that leave the folder, then extract."""
    tool = bsdtar()
    listing = subprocess.run([tool, "-tvf", str(archive)], capture_output=True, text=True, encoding="utf-8",
                             errors="replace", check=False)  # fmt: skip
    if listing.returncode != 0:
        raise VerifyError(f"cannot read the RAR: {listing.stderr.strip()[:200]}")
    rows = [line for line in listing.stdout.splitlines() if line.strip()]
    links = [r for r in rows if r.lstrip()[:1] in {"l", "h"}]
    names = subprocess.run([tool, "-tf", str(archive)], capture_output=True, text=True, encoding="utf-8",
                           errors="replace", check=False).stdout.splitlines()  # fmt: skip
    bad = [n for n in names if unsafe(n)]
    if links or bad:
        raise VerifyError(f"unsafe RAR members: {(links + bad)[:3]}")
    done = subprocess.run([tool, "-xf", str(archive), "-C", str(target)], capture_output=True, text=True,
                          encoding="utf-8", errors="replace", check=False)  # fmt: skip
    if done.returncode != 0:
        raise VerifyError(f"RAR extraction failed: {done.stderr.strip()[:200]}")
    escaped = [p for p in target.rglob("*") if p.is_symlink()]
    if escaped:
        raise VerifyError(f"extraction produced links: {escaped[:3]}")
    return len(names)


def extract(archive: Path, target: Path) -> int:
    if target.exists() and any(target.iterdir()):
        raise VerifyError(f"extraction folder is not empty: {target}")
    target.mkdir(parents=True, exist_ok=True)
    if archive.suffix.lower() == ".rar":
        return extract_rar(archive, target)
    if zipfile.is_zipfile(archive):
        with zipfile.ZipFile(archive) as z:
            bad = [i.filename for i in z.infolist() if unsafe(i.filename)]
            if bad or z.testzip() is not None:
                raise VerifyError(f"unsafe or corrupt zip: {bad[:3]}")
            z.extractall(target)
            return len(z.infolist())
    with tarfile.open(archive) as t:
        bad = [m.name for m in t if m.issym() or m.islnk() or unsafe(m.name)]
        if bad:
            raise VerifyError(f"unsafe tar members: {bad[:3]}")
        t.extractall(target, filter="data")
        return len(t.getnames())


def licence_lines(folder: Path) -> list[str]:
    found = []
    for path in sorted(folder.rglob("*")):
        if path.is_file() and path.suffix.lower() in {".txt", ".md", ""} and path.stat().st_size < 200_000:
            for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
                if "licen" in line.lower() or "creative commons" in line.lower():
                    found.append(f"{path.relative_to(folder).as_posix()}: {line.strip()[:160]}")
    return found[:20]


def find_dataset_root(folder: Path, source: dict) -> Path:
    if source["format"] == "coco_splits":
        hits = sorted(p.parent.parent for p in folder.rglob("_annotations.coco.json") if p.parent.name == "train")
        if not hits:
            raise VerifyError(f"no train/_annotations.coco.json under {folder}")
        return hits[0]
    marker = "mvtec_screws.json" if source["format"] == "coco_obb" else "data.yaml"
    hits = sorted(p.parent for p in folder.rglob(marker))
    if not hits:
        raise VerifyError(f"{marker} not found under {folder}")
    return hits[0]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("source")
    parser.add_argument("--archive", type=Path)
    parser.add_argument("--extract-to", type=Path)
    parser.add_argument("--reuse-extracted", action="store_true",
                        help="the extraction folder already holds this archive: do not extract again")
    args = parser.parse_args()
    try:
        source = merge_sources.load_sources()[args.source]
        base = HERE.parents[2] / "datasets" / "external" / args.source
        archive = args.archive or next(
            iter(sorted(base.glob("*.zip")) + sorted(base.glob("*.tar.gz")) + sorted(base.glob("*.rar"))), None
        )
        if archive is None or not archive.is_file():
            raise VerifyError(f"no archive found under {base}; download it manually first")
        report = {"archive": archive.name, **check_fingerprint(archive, source.get("expected", {}))}
        target = args.extract_to or base / "extracted"
        if args.reuse_extracted and target.is_dir() and any(target.iterdir()):
            report["members"] = "reused"
        else:
            report["members"] = extract(archive, target)
        report["licence_lines"] = licence_lines(target)
        root = find_dataset_root(target, source)
        report["inventory"] = merge_sources.inventory(source, root)
        print(json.dumps(report, indent=1))
        return 0 if report["inventory"]["ok"] else 1
    except (VerifyError, merge_sources.MergeError, KeyError, OSError, zipfile.BadZipFile, tarfile.TarError) as error:
        print(f"refused: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
