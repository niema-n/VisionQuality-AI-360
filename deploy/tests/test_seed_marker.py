"""An interrupted MS04 seed extraction must be detected and never mistaken for an initialised target.

Runs in a throw-away host folder bind-mounted into a container: no Docker volume is created or touched, so no stack
volume can be affected. Needs a reachable Docker daemon and a local image with sh/tar (skipped otherwise)."""

import gzip
import importlib.util
import io
import subprocess
import sys
import tarfile
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
SPEC = importlib.util.spec_from_file_location("vq360_launcher", HERE.parent / "vq360.py")
launcher = importlib.util.module_from_spec(SPEC)
sys.modules["vq360_launcher"] = launcher
SPEC.loader.exec_module(launcher)


def usable_image() -> str | None:
    if subprocess.run(["docker", "info"], capture_output=True).returncode != 0:
        return None
    for image in ("vq360-ms07:l15b", "vq360-ms07:local", "alpine"):
        if subprocess.run(["docker", "image", "inspect", image], capture_output=True).returncode == 0:
            return image
    return None


IMAGE = usable_image()


def archive_bytes() -> bytes:
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as tar:
        for name in ("a.txt", "b.txt"):
            payload = (name * 20000).encode()
            info = tarfile.TarInfo(name)
            info.size = len(payload)
            tar.addfile(info, io.BytesIO(payload))
    return buffer.getvalue()


@unittest.skipUnless(IMAGE, "no Docker daemon or no local image with sh/tar")
class SeedMarkerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.target = Path(self.tmp.name, "target")
        self.target.mkdir()
        self.archives = Path(self.tmp.name, "archives")
        self.archives.mkdir()

    def state(self):
        return launcher.seed_target_state(self.target.as_posix(), IMAGE)

    def test_empty_then_complete_extraction_is_initialised_without_marker(self):
        (self.archives / "ok.tgz").write_bytes(archive_bytes())
        self.assertEqual(self.state(), "empty")
        self.assertEqual(launcher.seed_extract(self.target.as_posix(), IMAGE, self.archives / "ok.tgz").returncode, 0)
        self.assertEqual(self.state(), "initialised")
        self.assertFalse((self.target / ".vq360-seed-incomplete").exists())
        self.assertEqual((self.target / "a.txt").stat().st_size, 20000 * 5)

    def test_interrupted_extraction_leaves_the_marker_and_is_reported_partial(self):
        (self.archives / "cut.tgz").write_bytes(
            gzip.compress(b"x" * 10)[:-6] + b"zz"
        )  # corrupt archive: tar fails midway
        result = launcher.seed_extract(self.target.as_posix(), IMAGE, self.archives / "cut.tgz")
        self.assertNotEqual(result.returncode, 0)
        self.assertTrue((self.target / ".vq360-seed-incomplete").exists())
        self.assertEqual(self.state(), "partial")

    def test_truncated_real_archive_is_partial_and_a_retry_does_not_overwrite_it(self):
        (self.archives / "cut.tgz").write_bytes(archive_bytes()[:60])  # truncated stream
        self.assertNotEqual(
            launcher.seed_extract(self.target.as_posix(), IMAGE, self.archives / "cut.tgz").returncode, 0
        )
        self.assertEqual(self.state(), "partial")
        before = sorted(p.name for p in self.target.iterdir())
        self.assertEqual(self.state(), "partial")  # the launcher refuses instead of extracting again
        self.assertEqual(sorted(p.name for p in self.target.iterdir()), before)

    def test_legacy_populated_target_without_marker_is_initialised(self):
        (self.target / "data.db").write_text("x", encoding="utf-8")
        self.assertEqual(self.state(), "initialised")


if __name__ == "__main__":
    unittest.main()
