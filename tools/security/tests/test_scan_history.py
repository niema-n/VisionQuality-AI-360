"""A secret that was added and later removed is still found in the commit that added it."""

import importlib.util
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).parents[1] / "scan_history.py"
SPEC = importlib.util.spec_from_file_location("scan_history", SCRIPT)
scan = importlib.util.module_from_spec(SPEC)
sys.modules["scan_history"] = scan
SPEC.loader.exec_module(scan)


@pytest.fixture
def repo(tmp_path, monkeypatch):
    def git(*args):
        return subprocess.run(["git", "-C", str(tmp_path), *args], capture_output=True, text=True, check=True).stdout

    git("init", "-q", "-b", "main")
    git("config", "user.email", "t@example.invalid")
    git("config", "user.name", "t")
    monkeypatch.chdir(tmp_path)

    def commit(files=None, remove=None, message="c"):
        for name, text in (files or {}).items():
            (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
            (tmp_path / name).write_text(text, encoding="utf-8")
            git("add", "-f", name)
        for name in remove or []:
            git("rm", "-q", "-f", name)
        git("commit", "-qm", message, "--allow-empty")
        return git("rev-parse", "HEAD").strip()

    commit({"a.txt": "ok\n"}, message="base")
    return commit


def test_a_secret_added_then_removed_is_flagged_although_head_is_clean(repo, capsys):
    bad = repo({"src/app.py": "db_password = 'S7rong-Passw0rd-value'\n"}, message="oops")  # secretscan: allow
    repo(remove=["src/app.py"], message="remove")
    assert scan.main(["main"]) == 1
    out = capsys.readouterr().out
    assert bad[:10] in out and "src/app.py:1 [assigned_secret_literal]" in out and "Passw0rd" not in out
    assert "3 commits scanned individually" in out


def test_a_forbidden_path_added_then_removed_is_flagged(repo, capsys):
    repo({"x/.state/db-password": "v\n"}, message="oops")
    repo(remove=["x/.state/db-password"], message="remove")
    assert scan.main(["main"]) == 1
    assert "x/.state/db-password [local_state]" in capsys.readouterr().out


def test_clean_history_passes_and_a_range_limits_the_scan(repo, capsys):
    base = subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True, check=True).stdout.strip()
    repo({"b.txt": "fine\n"})
    assert scan.main([f"{base}..HEAD"]) == 0
    assert "1 commits scanned individually" in capsys.readouterr().out


def test_removed_files_and_context_lines_do_not_trigger_findings(repo):
    repo({"a.txt": "ok\npassword_hash = os.environ['X']\n"})
    repo({"a.txt": "ok\npassword_hash = os.environ['X']\nnew = 1\n"})
    assert scan.main(["main"]) == 0
