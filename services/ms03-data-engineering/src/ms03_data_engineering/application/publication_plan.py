"""Translate qualified local publications into immutable storage references."""

import json
import re
from dataclasses import dataclass
from pathlib import Path
from uuid import NAMESPACE_URL, uuid5

import pandas as pd

from ms03_data_engineering.application.gold import load_silver_release
from ms03_data_engineering.application.pipeline import canonical_json, content_digest, verify_source_integrity
from ms03_data_engineering.configuration.settings import Settings
from ms03_data_engineering.dataset_audit import sha256_file
from ms03_data_engineering.domain.models import DatasetEntry, is_valid_dataset_id
from ms03_data_engineering.infrastructure.paths import resolve_confined

GOLD_FILES = {
    "train.parquet", "validation.parquet", "test-official.parquet", "test-primary.parquet",
    "provenance.json", "distribution.json", "leakage.json",
}


@dataclass(frozen=True)
class Artifact:
    layer: str
    relative_path: str
    path: Path
    sha256: str
    size: int
    kind: str = "artifact"


@dataclass(frozen=True)
class PublicationPlan:
    entry: DatasetEntry
    silver_version: str
    gold_version: str
    silver_provenance: dict
    gold_provenance: dict
    quality: dict[str, dict]
    artifacts: tuple[Artifact, ...]

    @property
    def operation_id(self) -> str:
        """Return the deterministic operation identifier for this Gold version."""
        return str(uuid5(NAMESPACE_URL, f"vq360/ms03/{self.entry.dataset_id}/{self.gold_version}"))

    def version_for(self, layer: str) -> str:
        """Use the shared Bronze/Silver version or the derived Gold version."""
        return self.gold_version if layer == "gold" else self.silver_version


def _read(directory: Path, name: str) -> dict:
    return json.loads(resolve_confined(directory, name).read_bytes())


def _artifacts(directory: Path, gold: bool) -> list[Artifact]:
    hashes = _read(directory, "checksums.json")
    if gold and hashes.keys() != GOLD_FILES:
        raise ValueError("Unexpected Gold artifact set")
    result = []
    for name, digest in sorted(hashes.items()):
        path = resolve_confined(directory, name)
        if sha256_file(path) != digest:
            raise ValueError("Publication artifact SHA-256 mismatch")
        layer = "gold" if gold else ("bronze" if name.startswith("bronze/") else "silver")
        result.append(Artifact(layer, name, path, digest, path.stat().st_size))
    manifest = resolve_confined(directory, "checksums.json")
    result.append(Artifact("gold" if gold else "silver", "checksums.json", manifest, sha256_file(manifest),
                           manifest.stat().st_size))
    return result


def build_plan(settings: Settings, catalogue: dict[str, DatasetEntry], dataset_id: str, gold: str) -> PublicationPlan:
    """Resolve versions from the known roots and verifiable Gold lineage."""
    if not is_valid_dataset_id(dataset_id) or dataset_id not in catalogue or not re.fullmatch(r"[0-9a-f]{64}", gold):
        raise ValueError("Expected a catalogue dataset and full Gold version")
    entry = catalogue[dataset_id]
    gold_dir = resolve_confined(settings.gold_root, f"{dataset_id}/{gold}")
    provenance = _read(gold_dir, "provenance.json")
    identity = {k: v for k, v in provenance.items() if k not in {"silver", "gold_version"}}
    silver = identity["silver_version"]
    if (provenance["gold_version"] != gold or identity["gold_schema"] != "1.0" or identity["dataset_id"] != dataset_id
            or content_digest(canonical_json(identity)) != gold or not re.fullmatch(r"[0-9a-f]{64}", silver)):
        raise ValueError("Unqualified Gold identity")
    silver_dir = resolve_confined(settings.silver_root, f"{dataset_id}/{silver}")
    config = resolve_confined(settings.config_dir, entry.audit_config)
    lineage, digest, images, files = load_silver_release(silver_dir, silver, entry, sha256_file(config))
    if identity["silver_checksums_sha256"] != digest or provenance["silver"] != lineage:
        raise ValueError("Gold lineage differs from qualified Silver")
    artifacts = _artifacts(gold_dir, gold=True) + _artifacts(silver_dir, gold=False)
    leakage = _read(gold_dir, "leakage.json")
    if leakage["official_conflicts"] or leakage["unresolved"] or not leakage["official_test_preserved"]:
        raise ValueError("Gold report contains blocking scientific findings")
    distribution = _read(gold_dir, "distribution.json")
    source = resolve_confined(settings.datasets_root, entry.dataset_dir)
    verify_source_integrity(source, files)
    primary = pd.read_parquet(resolve_confined(gold_dir, "test-primary.parquet"))
    trace = {field: images.set_index("image_id")[field].to_dict() for field in ("original_split", "pixel_sha256")}
    seen: set[str] = set()
    official: set[str] = set()
    for name in ("train", "validation", "test-official"):
        frame = pd.read_parquet(resolve_confined(gold_dir, f"{name}.parquet"))
        expected = "test" if name == "test-official" else "train"
        ids = set(frame.image_id)
        if (seen & ids or len(ids) != len(frame)
                or any(trace["original_split"].get(row.image_id) != expected
                       or trace["pixel_sha256"].get(row.image_id) != row.pixel_sha256
                       for row in frame.itertuples(index=False))):
            raise ValueError("Gold manifest identity or split mismatch")
        seen.update(ids)
        if expected == "test":
            official = ids
    excluded = {row["image_id"] for row in leakage["primary_exclusions"]}
    if (seen != set(images.image_id) or len(primary) != primary.image_id.nunique()
            or set(primary.image_id) != official - excluded or not excluded <= official):
        raise ValueError("Gold coverage or primary exclusions mismatch")
    artifacts.extend(
        Artifact("bronze", f"source/{row.relative_path}", resolve_confined(source, row.relative_path),
                 row.sha256, row.file_size_bytes, row.file_kind)
        for row in files.itertuples(index=False)
    )
    summary = _read(silver_dir, "quality.json")
    return PublicationPlan(
        entry, silver, gold, lineage, provenance,
        {"bronze": summary, "silver": summary, "gold": {"decision": "PASS", "distribution": distribution}},
        tuple(artifacts),
    )
