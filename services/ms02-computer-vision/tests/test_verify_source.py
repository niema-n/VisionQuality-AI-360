"""Fingerprint check, safe unpacking and the inventory report for manually downloaded sources."""

import hashlib
import importlib.util
import struct
import sys
import tarfile
import zipfile
import zlib
from pathlib import Path

import pytest

TOOLS = Path(__file__).parents[1] / "tools"
SPEC = importlib.util.spec_from_file_location("verify_source", TOOLS / "verify_source.py")
vs = importlib.util.module_from_spec(SPEC)
sys.modules["verify_source"] = vs
SPEC.loader.exec_module(vs)


def tiny_png():
    def chunk(kind, data):
        body = kind + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body) & 0xFFFFFFFF)

    raw = (b"\x00" + b"\x80" * 12) * 4
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", 4, 4, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(raw))
        + chunk(b"IEND", b"")
    )


def yolo_zip(path, names="['bolt']"):
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("data.yaml", f"train: train/images\nnames: {names}\n")
        z.writestr("train/images/a.png", tiny_png())
        z.writestr("train/labels/a.txt", "0 0.5 0.5 0.2 0.2")
        z.writestr("README.txt", "Licensed under CC BY 4.0\nsecond line")


def test_hash_and_size_mismatch_are_refused_before_anything_is_unpacked(tmp_path):
    archive = tmp_path / "a.zip"
    yolo_zip(archive)
    good = {"size_bytes": archive.stat().st_size, "sha256": hashlib.sha256(archive.read_bytes()).hexdigest()}
    assert vs.check_fingerprint(archive, good)["sha256"] == good["sha256"]
    with pytest.raises(vs.VerifyError, match="SHA-256"):
        vs.check_fingerprint(archive, {**good, "sha256": "0" * 64})
    with pytest.raises(vs.VerifyError, match="size"):
        vs.check_fingerprint(archive, {**good, "size_bytes": 1})


def test_zip_slip_absolute_and_drive_paths_are_refused(tmp_path):
    for name in ("../evil.txt", "/abs.txt", "C:/evil.txt", "a/../../x"):
        bad = tmp_path / "bad.zip"
        with zipfile.ZipFile(bad, "w") as z:
            z.writestr(name, "x")
        with pytest.raises(vs.VerifyError, match="unsafe"):
            vs.extract(bad, tmp_path / ("out_" + str(abs(hash(name)))))
    assert not (tmp_path.parent / "evil.txt").exists()


def test_tar_links_are_refused_and_a_non_empty_target_is_never_used(tmp_path):
    bad = tmp_path / "bad.tar.gz"
    with tarfile.open(bad, "w:gz") as t:
        info = tarfile.TarInfo("link")
        info.type = tarfile.SYMTYPE
        info.linkname = "/etc/passwd"
        t.addfile(info)
    with pytest.raises(vs.VerifyError, match="unsafe tar"):
        vs.extract(bad, tmp_path / "t1")
    busy = tmp_path / "busy"
    busy.mkdir()
    (busy / "keep.txt").write_text("x")
    archive = tmp_path / "a.zip"
    yolo_zip(archive)
    with pytest.raises(vs.VerifyError, match="not empty"):
        vs.extract(archive, busy)
    assert (busy / "keep.txt").read_text() == "x"


def test_extraction_reports_licence_lines_and_the_taxonomy_inventory(tmp_path):
    archive = tmp_path / "a.zip"
    yolo_zip(archive)
    target = tmp_path / "out"
    assert vs.extract(archive, target) == 4
    assert any("CC BY 4.0" in line for line in vs.licence_lines(target))
    source = {**vs.merge_sources.load_sources()["mendeley_bolts"], "expected": {}}  # the fixture is one image
    root = vs.find_dataset_root(target, source)
    report = vs.merge_sources.inventory(source, root)
    assert report["classes"] == {"bolt": 1} and report["ok"]


def test_an_unmapped_class_makes_the_inventory_fail(tmp_path):
    archive = tmp_path / "a.zip"
    yolo_zip(archive, "['rivet']")
    target = tmp_path / "out"
    vs.extract(archive, target)
    source = vs.merge_sources.load_sources()["mendeley_bolts"]
    assert not vs.merge_sources.inventory(source, vs.find_dataset_root(target, source))["ok"]


def test_rar_members_are_listed_and_checked_before_extraction(tmp_path, monkeypatch):
    calls = []

    def fake_run(command, **kwargs):
        calls.append(command[1])
        text = {"-tvf": "-rw-r--r-- 0 a b 3 Jan 1 00:00 ok/a.jpg\nlrwxrwxrwx 0 a b 0 Jan 1 00:00 evil -> /etc/passwd\n",
                "-tf": "ok/a.jpg\nevil\n"}[command[1]]  # fmt: skip
        return type("R", (), {"returncode": 0, "stdout": text, "stderr": ""})()

    monkeypatch.setattr(vs, "bsdtar", lambda: "bsdtar")
    monkeypatch.setattr(vs.subprocess, "run", fake_run)
    (tmp_path / "t").mkdir()
    with pytest.raises(vs.VerifyError, match="unsafe RAR members"):
        vs.extract_rar(tmp_path / "x.rar", tmp_path / "t")
    assert "-xf" not in calls, "nothing is extracted from an archive with a link"
    escaping = type("R", (), {"returncode": 0, "stdout": "../up/a.jpg\n", "stderr": ""})()
    monkeypatch.setattr(vs.subprocess, "run", lambda command, **kwargs: escaping)
    with pytest.raises(vs.VerifyError, match="unsafe RAR members"):
        vs.extract_rar(tmp_path / "x.rar", tmp_path / "t")
