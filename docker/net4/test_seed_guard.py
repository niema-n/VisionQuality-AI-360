# ruff: noqa: E501
"""Protection tests of seed_predictive_qualification.py: only isolated vq360q<N>-ms05_quality volumes may ever be written."""

import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import seed_predictive_qualification as seed  # noqa: E402

REFUSED = [
    "vq360-net4-ms05_quality",  # historical net4 stack (the volume once written by mistake)
    "vq360-l15c-ms05_quality",  # main stack
    "vq360-l15b-verify-ms05_quality",
    "vq360-ms05_quality",
    "vq360q16-ms05_prefect",  # isolated stack but not the quality volume
    "vq360q-ms05_quality",  # no number
    "vq360q16-ms05_quality-old",
    "prefix-vq360q16-ms05_quality",
    "../vq360q16-ms05_quality",
    "/var/lib/docker/volumes/vq360q16-ms05_quality",
    "",
    None,
]


class SeedGuard(unittest.TestCase):
    def test_isolated_volume_is_accepted(self):
        for name in ("vq360q16-ms05_quality", "vq360q165-ms05_quality", "vq360q1-ms05_quality"):
            self.assertEqual(seed.check_volume(name), name)

    def test_everything_else_is_refused(self):
        for name in REFUSED:
            with self.subTest(name=name), self.assertRaises(SystemExit):
                seed.check_volume(name)

    def test_volume_is_mandatory_on_the_host(self):
        with mock.patch.object(seed.Path, "is_dir", return_value=False), mock.patch.object(seed.subprocess, "run") as run:
            with self.assertRaises(SystemExit):
                seed.main([])
            run.assert_not_called()

    def test_refused_volume_never_reaches_docker(self):
        with mock.patch.object(seed.Path, "is_dir", return_value=False), mock.patch.object(seed.subprocess, "run") as run:
            with self.assertRaises(SystemExit):
                seed.main(["--volume", "vq360-net4-ms05_quality"])
            run.assert_not_called()

    def test_missing_volume_is_not_created_implicitly(self):
        calls = []

        def fake(command, **_):
            calls.append(command)
            return subprocess.CompletedProcess(command, 1)

        with mock.patch.object(seed.subprocess, "run", side_effect=fake):
            with self.assertRaises(SystemExit):
                seed.host_mode("vq360q99-ms05_quality", "img", False)
        self.assertTrue(all(c[:3] == ["docker", "volume", "inspect"] for c in calls))

    def test_existing_isolated_volume_runs_offline_and_non_root(self):
        calls = []

        def fake(command, **_):
            calls.append(command)
            return subprocess.CompletedProcess(command, 0)

        with mock.patch.object(seed.subprocess, "run", side_effect=fake):
            self.assertEqual(seed.host_mode("vq360q16-ms05_quality", "img", True), 0)
        run = calls[-1]
        self.assertIn("none", run)
        self.assertIn("10015:10015", run)
        self.assertIn("vq360q16-ms05_quality:/quality", run)
        self.assertEqual(run[-1], "--remove")


if __name__ == "__main__":
    unittest.main()
