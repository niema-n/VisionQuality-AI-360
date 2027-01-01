"""The delivery preparation refuses unsafe destinations and never publishes or commits."""

import importlib.util
import sys
from pathlib import Path

SPEC = importlib.util.spec_from_file_location(
    "prepare_delivery", Path(__file__).parents[2] / "tools" / "prepare_delivery.py"
)
pd = importlib.util.module_from_spec(SPEC)
sys.modules["prepare_delivery"] = pd
SPEC.loader.exec_module(pd)


def test_destination_must_be_outside_the_project_and_empty(tmp_path):
    assert "outside" in pd.refusal(pd.REPO / "delivery")
    assert "outside" in pd.refusal(pd.REPO.parent)
    (tmp_path / "x").write_text("1")
    assert "not empty" in pd.refusal(tmp_path)
    assert pd.refusal(tmp_path / "new") is None


def test_provenance_states_the_snapshot_and_the_third_party_parts():
    text = pd.provenance("abc1234", 700)
    assert "abc1234" in text and "new history" in text and "anomalib==2.9.0" in text and "not in this" in text
    assert "not claim" in text and "third_party" not in text


def test_refresh_replaces_only_an_uncommitted_snapshot_of_the_tool(tmp_path):
    import subprocess

    dest = tmp_path / "snap"
    dest.mkdir()
    (dest / "PROVENANCE.md").write_text("x")
    subprocess.run(["git", "init", "-q"], cwd=dest, check=True)
    assert pd.refusal(dest) is not None and pd.refusal(dest, refresh=True) is None
    (dest / "f").write_text("1")
    subprocess.run(["git", "add", "-A"], cwd=dest, check=True)
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "c"], cwd=dest, check=True)
    assert "not empty" in pd.refusal(dest, refresh=True)  # a committed folder is never replaced
    other = tmp_path / "other"
    other.mkdir()
    (other / "mine.txt").write_text("1")
    assert "not empty" in pd.refusal(other, refresh=True)


def test_mvtec_derived_images_are_not_delivered_and_the_provenance_says_so():
    assert any("mvtec_ad" in pattern for pattern in pd.NOT_DELIVERED)
    assert "MVTec AD" in pd.provenance("abc1234", 1) and "CC BY-NC-SA" in pd.provenance("abc1234", 1)
    tracked = pd.git("ls-files", "docs/refactoring/l15c3c/overlays").split()
    covered = {path.as_posix() for pattern in pd.NOT_DELIVERED for path in Path(pd.REPO).glob(pattern)}
    # In the delivery folder these images are gone by design: only the source repository can check the coverage.
    derived = [t for t in tracked if "mvtec_ad" in t]
    if derived:
        assert covered and all(Path(pd.REPO, t).as_posix() in covered for t in derived)


def test_anomalib_vestiges_are_never_delivered(tmp_path):
    for name in ("third_party", "third-party-programs.txt", "docker/ms02-base/run_library_tests.sh"):
        assert name in pd.NOT_DELIVERED and name in pd.FORBIDDEN
    (tmp_path / "third_party" / "anomalib").mkdir(parents=True)
    (tmp_path / "src" / "anomalib").mkdir(parents=True)
    (tmp_path / "third_party" / "anomalib" / "t.py").write_text("x")
    assert pd.residues(tmp_path) == ["src/anomalib", "third_party"]
    pd.remove(tmp_path / "third_party")
    pd.remove(tmp_path / "src")
    assert pd.residues(tmp_path) == []


def check_edits_against_sources():
    for name, pairs in pd.DELIVERY_EDITS.items():
        text = Path(pd.REPO, name).read_text(encoding="utf-8").replace("\r\n", "\n")
        assert all(text.count(old) == 1 for old, _ in pairs), name


def test_delivery_edits_apply_to_the_tracked_files_and_stop_when_they_drift(tmp_path):
    if Path(
        pd.REPO, "third_party"
    ).is_dir():  # a snapshot already carries the edits: only the working repository checks them
        check_edits_against_sources()
    (tmp_path / "f.txt").write_text("one two", encoding="utf-8")
    pd.apply_delivery_edits(tmp_path, {"f.txt": [("one", "1")]})
    assert (tmp_path / "f.txt").read_text(encoding="utf-8") == "1 two"
    try:
        pd.apply_delivery_edits(tmp_path, {"f.txt": [("absent", "x")]})
    except SystemExit as error:
        assert "no longer applies" in str(error)
    else:
        raise AssertionError("a stale edit must stop the preparation")
