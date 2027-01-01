"""tools/check_local_locks.py: a missing poetry.lock is reported (partial Poetry compliance), divergences fail."""

import contextlib
import io
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
import check_local_locks  # noqa: E402

FILES = ("pyproject.toml", "requirements-local.lock.txt", "requirements-browser.lock.txt")


def run_in(folder: Path):
    check_local_locks.ROOT = folder
    buffer = io.StringIO()
    with contextlib.redirect_stdout(buffer):
        code = check_local_locks.main()
    return code, buffer.getvalue()


class LocalLockTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="lock check ")
        self.folder = Path(self.tmp.name)
        for name in FILES:
            shutil.copy(ROOT / name, self.folder / name)
        self.addCleanup(self.tmp.cleanup)
        self.addCleanup(setattr, check_local_locks, "ROOT", ROOT)

    def test_missing_poetry_lock_is_reported_not_silently_accepted(self):
        code, output = run_in(self.folder)
        self.assertEqual(code, 0)
        self.assertIn("poetry.lock is not present", output)

    def test_pin_mismatch_in_requirements_lock_fails(self):
        path = self.folder / "requirements-local.lock.txt"
        path.write_text(path.read_text().replace("ruff==0.17.7", "ruff==0.17.6"), encoding="utf-8")
        code, output = run_in(self.folder)
        self.assertEqual(code, 1)
        self.assertIn("MISMATCH", output)

    def test_diverging_poetry_lock_fails_and_matching_one_passes(self):
        lock = '[[package]]\nname = "ruff"\nversion = "0.17.7"\n'
        (self.folder / "poetry.lock").write_text(lock, encoding="utf-8")
        self.assertEqual(run_in(self.folder)[0], 0)
        (self.folder / "poetry.lock").write_text(lock.replace("0.17.7", "0.1.0"), encoding="utf-8")
        code, output = run_in(self.folder)
        self.assertEqual(code, 1)
        self.assertIn("poetry.lock: ruff", output)

    def test_the_committed_locks_agree(self):
        code, output = run_in(ROOT)
        self.assertEqual(code, 0, output)


if __name__ == "__main__":
    unittest.main()
