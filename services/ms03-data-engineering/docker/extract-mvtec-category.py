"""Verify and install one pinned MVTec AD category into a new source directory."""

import argparse
import hashlib
import json
import re
import shutil
import tarfile
from pathlib import Path, PurePosixPath
from tempfile import TemporaryDirectory


def extract(archive: Path, destination: Path, entry: dict) -> None:
    expected = entry["source_archive"]
    with archive.open("rb") as file:
        digest = hashlib.file_digest(file, "sha256").hexdigest()
        if digest != expected["sha256"] or file.tell() != expected["size_bytes"]:
            raise ValueError("Archive size or SHA-256 differs from the catalogue")
        category = entry["dataset_dir"]
        target = destination / category
        if target.exists() or target.is_symlink():
            raise FileExistsError("Category already exists")
        file.seek(0)
        with TemporaryDirectory(prefix=".mvtec-", dir=destination) as staging:
            root = Path(staging) / category
            seen: set[PurePosixPath] = set()
            with tarfile.open(fileobj=file, mode="r|xz") as package:
                for member in package:
                    path = PurePosixPath(member.name)
                    if (
                        path.as_posix() != member.name.rstrip("/") or not path.parts or path.parts[0] != category
                        or any(re.fullmatch(r"[a-z0-9_]+(?:\.(?:png|txt))?", part) is None for part in path.parts)
                        or path in seen
                    ):
                        raise ValueError("Unsafe or duplicate category archive member")
                    seen.add(path)
                    output = Path(staging).joinpath(*path.parts)
                    if member.isdir():
                        output.mkdir(parents=True, exist_ok=True)
                        continue
                    if not member.isfile():
                        raise ValueError("Category archive contains a special file or link")
                    output.parent.mkdir(parents=True, exist_ok=True)
                    source = package.extractfile(member)
                    if source is None:
                        raise ValueError("Archive member content unavailable")
                    with source, output.open("xb") as file_out:
                        shutil.copyfileobj(source, file_out)
                    output.chmod(0o444)
            if not (root / "train").is_dir() or not (root / "test").is_dir() or not (root / "license.txt").is_file():
                raise ValueError("Category archive lacks expected source material")
            root.rename(target)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("category", choices=("metal_nut", "screw"))
    parser.add_argument("archive", type=Path)
    parser.add_argument("destination", type=Path)
    args = parser.parse_args()
    catalogue = Path(__file__).resolve().parents[1] / "config" / "catalog.json"
    selected = next(row for row in json.loads(catalogue.read_bytes())["datasets"] if row["product_category"] == args.category)
    extract(args.archive, args.destination, selected)
    print(f"Verified and installed {args.category}")
