"""The purge tool only ever touches unprotected loose blobs that duplicate a sensitive local file."""

import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).parents[1] / "purge_sensitive_objects.py"
SPEC = importlib.util.spec_from_file_location("purge_sensitive_objects", SCRIPT)
purge = importlib.util.module_from_spec(SPEC)
sys.modules["purge_sensitive_objects"] = purge
SPEC.loader.exec_module(purge)

SECRET = "S-" + "x9F2kQ7vLm3Zp8Rt-fake-value\n"


class Repo:
    def __init__(self, root: Path):
        self.root = root

    def git(self, *args, check=True, stdin=None):
        return subprocess.run(["git", "-C", str(self.root), *args], capture_output=True, text=True, check=check,
                              input=stdin).stdout.strip()  # fmt: skip

    def oid(self, name):
        return self.git("hash-object", name)

    def exists(self, oid):
        return subprocess.run(["git", "-C", str(self.root), "cat-file", "-e", oid], capture_output=True).returncode == 0

    def loose(self, oid):
        return (self.root / ".git" / "objects" / oid[:2] / oid[2:]).is_file()

    def accident(self):
        """`git add -f` on the ignored secret, then undo: a loose unreachable blob."""
        self.git("add", "-f", ".state/db-password")
        self.git("reset", "-q")


@pytest.fixture
def repo(tmp_path):
    r = Repo(tmp_path)
    r.git("init", "-q", "-b", "main")
    r.git("config", "user.email", "t@example.invalid")
    r.git("config", "user.name", "t")
    (tmp_path / ".gitignore").write_text(".state/\n")
    (tmp_path / "a.txt").write_text("a\n")
    (tmp_path / ".state").mkdir()
    (tmp_path / ".state" / "db-password").write_text(SECRET)
    r.git("add", ".gitignore", "a.txt")
    r.git("commit", "-qm", "base")
    r.secret = r.oid(".state/db-password")
    return r


def candidates(repo):
    return purge.plan(repo.root)["targets"]


def test_accidental_blob_is_the_only_candidate_and_dry_run_changes_nothing(repo):
    repo.accident()
    assert repo.loose(repo.secret)
    found = purge.plan(repo.root)
    assert list(found["targets"]) == [repo.secret]
    assert repo.loose(repo.secret), "planning must not touch the object store"
    assert purge.main(["--repo", str(repo.root)]) == 0
    assert repo.loose(repo.secret)


def test_a_staged_secret_is_never_a_candidate(repo):
    repo.git("add", "-f", ".state/db-password")
    assert purge.plan(repo.root)["targets"] == {}


def test_blob_staged_under_another_name_is_protected_by_the_index(repo):
    (repo.root / "copy.txt").write_text(SECRET)
    repo.git("add", "copy.txt")
    found = purge.plan(repo.root)
    assert found["targets"] == {} and found["skipped_protected"] == 1


def test_blob_kept_alive_by_a_reflog_entry_is_protected(repo):
    repo.git("add", "-f", ".state/db-password")
    repo.git("commit", "-qm", "oops")
    repo.git("reset", "-q", "--hard", "HEAD~1")
    assert repo.exists(repo.secret)
    assert candidates(repo) == {}


def test_blob_inside_an_unreachable_wip_commit_is_protected_with_its_tree(repo):
    repo.git("checkout", "-qb", "wip")
    repo.git("add", "-f", ".state/db-password")
    repo.git("commit", "-qm", "WIP")
    wip = repo.git("rev-parse", "HEAD")
    repo.git("checkout", "-q", "main")
    repo.git("branch", "-D", "wip")
    repo.git("reflog", "expire", "--expire=now", "--all")
    assert repo.git("fsck", "--unreachable", "--no-reflogs", "--no-progress").count("commit") >= 1
    found = purge.plan(repo.root)
    assert found["targets"] == {}
    assert repo.secret in found["keep"] and wip in found["keep"]


def test_blob_listed_by_a_dangling_tree_is_protected(repo):
    repo.git("add", "-f", ".state/db-password")
    repo.git("write-tree")
    repo.git("reset", "-q")
    assert candidates(repo) == {}


def test_packed_object_is_never_a_candidate(repo):
    repo.accident()
    repo.git("pack-objects", ".git/objects/pack/pack", stdin=repo.secret + "\n")
    repo.git("prune-packed")
    assert not repo.loose(repo.secret) and repo.exists(repo.secret)
    found = purge.plan(repo.root)
    assert found["targets"] == {} and found["skipped_not_loose"] == 1


def test_quarantine_moves_only_candidates_and_restore_brings_them_back(repo):
    repo.accident()
    other = repo.git("hash-object", "-w", "--stdin", stdin="unrelated unreachable content\n")
    keep_before = purge.plan(repo.root)["keep"]
    found = purge.plan(repo.root)
    target = purge.quarantine(repo.root, found)
    assert not repo.exists(repo.secret) and repo.exists(other), "only the sensitive duplicate leaves the store"
    assert purge.verify_keep(repo.root, keep_before) == []
    assert (target / "manifest.json").is_file()
    assert purge.restore(repo.root, target) == 1
    assert repo.exists(repo.secret)


def test_a_failed_safety_check_rolls_the_move_back(repo, monkeypatch):
    repo.accident()
    found = purge.plan(repo.root)
    monkeypatch.setattr(purge, "verify_keep", lambda *_: ["deadbeef missing"])
    with pytest.raises(purge.PurgeError):
        purge.quarantine(repo.root, found)
    assert repo.exists(repo.secret)


def test_refuses_with_a_second_worktree_or_an_operation_in_progress(repo, tmp_path_factory):
    repo.accident()
    (repo.root / ".git" / "index.lock").write_text("")
    with pytest.raises(purge.PurgeError, match="in progress"):
        purge.plan(repo.root)
    (repo.root / ".git" / "index.lock").unlink()
    repo.git("worktree", "add", "-q", str(tmp_path_factory.mktemp("wt") / "w"), "-b", "other")
    with pytest.raises(purge.PurgeError, match="worktrees"):
        purge.plan(repo.root)


def test_irreversible_purge_needs_an_explicit_flag(repo):
    repo.accident()
    target = purge.quarantine(repo.root, purge.plan(repo.root))
    assert purge.main(["--repo", str(repo.root), "--purge", str(target)]) == 2
    assert target.exists()
    assert purge.main(["--repo", str(repo.root), "--purge", str(target), "--yes-irreversible"]) == 0
    assert not target.exists() and not repo.exists(repo.secret)


# --- path restrictions of --restore and --purge -------------------------------------------------------------


def quarantined(repo):
    repo.accident()
    return purge.quarantine(repo.root, purge.plan(repo.root))


def test_restore_and_purge_refuse_any_folder_outside_the_quarantine(repo, tmp_path_factory):
    quarantined(repo)
    outside = tmp_path_factory.mktemp("victim")
    (outside / "keep.txt").write_text("precious")
    for call in (purge.restore, purge.purge):
        with pytest.raises(purge.PurgeError, match="dated folder"):
            call(repo.root, outside)
    assert (outside / "keep.txt").read_text() == "precious"
    assert purge.main(["--repo", str(repo.root), "--purge", str(outside), "--yes-irreversible"]) == 2
    assert (outside / "keep.txt").exists()


@pytest.mark.parametrize(
    "relative",
    [
        ".git/objects",
        ".git",
        ".",
        ".git/vq-quarantine",
        ".git/vq-quarantine/evil",
        ".git/vq-quarantine/../objects",
        ".git/vq-quarantine/20260101T000000/..",
    ],
)
def test_parents_traversal_and_non_stamp_names_are_refused(repo, relative):
    quarantined(repo)
    before = sorted(p.name for p in (repo.root / ".git").iterdir())
    with pytest.raises(purge.PurgeError):
        purge.purge(repo.root, repo.root / relative)
    assert sorted(p.name for p in (repo.root / ".git").iterdir()) == before


def test_a_quarantine_without_a_valid_manifest_is_refused(repo):
    target = quarantined(repo)
    (target / "manifest.json").write_text("{not json")
    with pytest.raises(purge.PurgeError, match="malformed"):
        purge.restore(repo.root, target)
    (target / "manifest.json").write_text(json.dumps({"objects": ["../../x"]}))
    with pytest.raises(purge.PurgeError, match="object id"):
        purge.purge(repo.root, target)
    (target / "manifest.json").unlink()
    with pytest.raises(purge.PurgeError, match="no manifest"):
        purge.restore(repo.root, target)


def test_a_file_the_manifest_does_not_list_blocks_everything_and_is_never_deleted(repo):
    target = quarantined(repo)
    stray = target / "ab" / "stray.txt"
    stray.parent.mkdir()
    stray.write_text("not mine")
    for call in (purge.restore, purge.purge):
        with pytest.raises(purge.PurgeError, match="not listed"):
            call(repo.root, target)
    assert stray.exists() and (target / "manifest.json").exists()
    assert not repo.exists(repo.secret), "nothing was restored either"


def test_a_tampered_object_is_refused_before_anything_moves(repo):
    target = quarantined(repo)
    file = target / repo.secret[:2] / repo.secret[2:]
    file.chmod(0o644)
    file.write_bytes(b"corrupt")
    with pytest.raises(purge.PurgeError, match="valid loose object"):
        purge.restore(repo.root, target)
    assert file.exists() and not repo.loose(repo.secret)


def test_an_object_that_hashes_to_another_id_is_refused(repo):
    import zlib

    target = quarantined(repo)
    file = target / repo.secret[:2] / repo.secret[2:]
    file.chmod(0o644)
    file.write_bytes(zlib.compress(b"blob 4\0evil"))
    with pytest.raises(purge.PurgeError, match="hash to its id"):
        purge.purge(repo.root, target)
    assert file.exists()


def test_a_link_in_place_of_the_quarantine_is_refused(repo, tmp_path_factory):
    import os

    quarantined(repo)
    outside = tmp_path_factory.mktemp("elsewhere")
    link = repo.root / ".git" / "vq-quarantine" / "20260101T000000"
    try:
        os.symlink(outside, link, target_is_directory=True)
    except (OSError, NotImplementedError):
        junction = subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(outside)], capture_output=True)
        if os.name != "nt" or junction.returncode != 0:
            pytest.skip("neither symbolic links nor junctions can be created here")
    with pytest.raises(purge.PurgeError, match="link|dated folder"):
        purge.purge(repo.root, link)
    assert outside.exists()


def test_restore_only_moves_listed_objects_into_the_object_store_and_removes_the_folder(repo):
    target = quarantined(repo)
    assert not repo.exists(repo.secret)
    assert purge.restore(repo.root, target) == 1
    assert repo.loose(repo.secret) and not target.exists()


def test_repo_option_must_be_the_top_level_folder(repo):
    (repo.root / "sub").mkdir()
    assert purge.main(["--repo", str(repo.root / "sub")]) == 2
