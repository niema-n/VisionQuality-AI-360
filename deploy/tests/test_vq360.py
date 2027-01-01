"""Targeted tests of the portable launcher: configuration, artifacts, checks and failure modes (nothing is started).

python -m unittest discover -s deploy/tests -v        # standard library only
"""

import contextlib
import hashlib
import io
import json
import os
import shutil
import socket
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "deploy"))
import vq360  # noqa: E402


def captured(function, *args, **kwargs):
    buffer = io.StringIO()
    with contextlib.redirect_stdout(buffer):
        code = function(*args, **kwargs)
    return code, buffer.getvalue()


class ConfigurationTests(unittest.TestCase):
    def test_env_file_is_parsed_and_environment_wins(self):
        with tempfile.TemporaryDirectory(prefix="vq360 dir ") as folder:
            env = Path(folder) / ".env"
            env.write_text('# comment\nVQ360_PROFILE=full\nVQ360_PORT_PORTAL="9999"\nBROKEN LINE\n', encoding="utf-8")
            values = vq360.read_env_file(env)
            self.assertEqual(values, {"VQ360_PROFILE": "full", "VQ360_PORT_PORTAL": "9999"})
            with (
                mock.patch.object(vq360, "REPO", Path(folder)),
                mock.patch.dict(os.environ, {"VQ360_PORT_PORTAL": "9111"}),
            ):
                cfg = vq360.config()
            self.assertEqual((cfg["VQ360_PROFILE"], cfg["VQ360_PORT_PORTAL"]), ("full", "9111"))

    def test_unknown_profile_is_refused(self):
        with self.assertRaises(SystemExit):
            vq360.config("everything")

    def test_defaults_are_portable(self):
        text = json.dumps(vq360.DEFAULTS)
        self.assertNotIn(str(Path.home()), text)  # no personal home folder
        self.assertNotIn(":\\", text)  # no absolute Windows path
        self.assertFalse(Path(vq360.DEFAULTS["VQ360_STATE_DIR"]).is_absolute())

    def test_relative_paths_resolve_inside_the_repository(self):
        self.assertEqual(vq360.path_of(".vq360/state"), ROOT / ".vq360/state")


class ArtifactTests(unittest.TestCase):
    def cfg(self, folder):
        return {**vq360.DEFAULTS, "VQ360_ARTIFACTS_DIR": str(folder)}

    def test_missing_artifacts_are_reported_not_invented(self):
        with tempfile.TemporaryDirectory(prefix="art dir ") as folder:
            states = {r["id"]: r["state"] for r in vq360.artifact_status(self.cfg(folder))}
        self.assertNotIn("resnet18-backbone", states)  # only needed by the full profile
        self.assertEqual(states["ms02-model-bottle"], "missing")
        self.assertTrue(all(v == "missing" for v in states.values()))

    def test_correct_file_is_accepted_and_corrupt_one_refused(self):
        with tempfile.TemporaryDirectory(prefix="art dir ") as folder:
            base = Path(folder)
            shutil.copy(ROOT / "artifacts" / "excluded-sha256.txt", base / "excluded-sha256.txt")
            (base / "models").mkdir()
            size = next(
                i["bytes"] for i in json.loads(vq360.MANIFEST.read_text())["artifacts"] if i["id"] == "ms02-model-screw"
            )
            (base / "models" / "screw.pt").write_bytes(b"x" * size)  # right size, wrong content
            (base / "models" / "bottle.pt").write_bytes(b"short")  # wrong size
            states = {r["id"]: r["state"] for r in vq360.artifact_status(self.cfg(base))}
        self.assertEqual(states["ms01-excluded-hashes"], "ok")
        self.assertEqual(states["ms02-model-screw"], "corrupt (sha256)")
        self.assertEqual(states["ms02-model-bottle"], "corrupt (size)")

    def test_import_refuses_corrupted_files(self):
        with (
            tempfile.TemporaryDirectory(prefix="src dir ") as source,
            tempfile.TemporaryDirectory(prefix="dst dir ") as target,
        ):
            (Path(source) / "models").mkdir()
            (Path(source) / "models" / "bottle.pt").write_bytes(b"not the model")
            args = type("A", (), {"action": "import", "folder": source})()
            with mock.patch.object(vq360, "config", return_value={**vq360.DEFAULTS, "VQ360_ARTIFACTS_DIR": target}):
                code, output = captured(vq360.artifacts_command, args)
            self.assertEqual(code, 1)
            self.assertIn("REFUSED", output)
            self.assertFalse((Path(target) / "models" / "bottle.pt").exists())

    def test_manifest_is_consistent(self):
        manifest = json.loads(vq360.MANIFEST.read_text(encoding="utf-8"))
        for item in manifest["artifacts"]:
            self.assertIn(item["redistribution"], {"yes", "not_established", "not_applicable", "public_download"})
            if item["kind"] != "ollama_model":
                self.assertEqual(len(item["sha256"]), 64)
            if item["redistribution"] == "public_download":
                self.assertTrue(item["url"].startswith("https://"))
        tracked = next(i for i in manifest["artifacts"] if i["id"] == "ms01-excluded-hashes")
        self.assertEqual(
            hashlib.sha256((ROOT / "artifacts" / tracked["path"]).read_bytes()).hexdigest(), tracked["sha256"]
        )
        self.assertEqual(
            next(i for i in manifest["artifacts"] if i["id"] == "ollama-qwen3-vl-2b-instruct")["digest"][:12],
            "afc393e3572c",
        )


class DoctorTests(unittest.TestCase):
    def test_invalid_port_value_is_reported_without_a_traceback(self):
        cfg = {**vq360.config("demo"), "VQ360_PORT_PORTAL": "abc"}
        code, output = captured(vq360.doctor, cfg)
        self.assertEqual(code, 1)
        self.assertIn("VQ360_PORT_PORTAL='abc' is not a port number", output)

    def test_wsl_without_docker_integration_is_named_explicitly(self):
        with mock.patch.object(vq360.platform, "system", return_value="Linux"):
            windows_cli = vq360.docker_unreachable_message("/mnt/c/Docker/resources/bin/docker")
            stub = vq360.docker_unreachable_message("/usr/bin/docker", "activate the WSL integration in Docker")
            native = vq360.docker_unreachable_message("/usr/bin/docker", "Cannot connect to the Docker daemon")
        self.assertIn("WSL integration", windows_cli)
        self.assertIn("WSL integration", stub)
        self.assertNotIn("WSL", native)
        self.assertIn("start Docker Desktop", native)

    def test_docker_missing_is_an_actionable_error(self):
        with mock.patch.object(vq360.shutil, "which", return_value=None):
            code, output = captured(vq360.doctor, vq360.config("demo"))
        self.assertEqual(code, 1)
        self.assertIn("Docker is not installed", output)

    def test_docker_daemon_down_is_an_actionable_error(self):
        failed = mock.Mock(returncode=1, stdout="", stderr="cannot connect")
        with (
            mock.patch.object(vq360.shutil, "which", return_value="docker"),
            mock.patch.object(vq360, "run", return_value=failed),
        ):
            code, output = captured(vq360.doctor, vq360.config("demo"))
        self.assertEqual(code, 1)
        self.assertIn("daemon does not answer", output)

    def test_port_conflict_is_detected(self):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as server:
            server.bind(("127.0.0.1", 0))
            server.listen(1)
            busy = server.getsockname()[1]
            self.assertFalse(vq360.port_free(busy))
            with mock.patch.dict(os.environ, {"VQ360_PORT_PORTAL": str(busy)}):
                code, output = captured(vq360.doctor, vq360.config("demo"))
        self.assertIn(f"port {busy} (VQ360_PORT_PORTAL) is already in use", output)
        self.assertEqual(code, 1)

    def test_demo_profile_is_lighter_than_full(self):
        demo, full = vq360.PROFILES["demo"], vq360.PROFILES["full"]
        self.assertLess(len(demo["projects"]), len(full["projects"]))
        self.assertLess(demo["ram_gb"], full["ram_gb"])
        self.assertNotIn("ms06", demo["projects"])  # the assistant is optional in the light profile
        self.assertIn("ms06", full["projects"])
        self.assertTrue({"ms07", "ms01", "ms02", "ms04-registry", "portal", "gateway"} <= set(demo["projects"]))


class RestartTests(unittest.TestCase):
    def test_own_ports_are_not_reported_as_conflicts(self):
        listing = mock.Mock(
            stdout="127.0.0.1:9743->8443/tcp\n127.0.0.1:8729->8000/tcp, [::]:8729->8000/tcp\n8000/tcp\n"
        )
        with mock.patch.object(vq360, "run", return_value=listing):
            self.assertEqual(vq360.own_published_ports("vq360app"), {9743, 8729})


class StartRefusalTests(unittest.TestCase):
    def test_start_without_artifacts_stops_with_instructions(self):
        args = type(
            "A",
            (),
            {
                "profile": "demo",
                "force": True,
                "allow_missing_artifacts": False,
                "no_build": True,
                "with_assistant": False,
                "with_observability": False,
            },
        )()
        with (
            tempfile.TemporaryDirectory(prefix="empty art ") as folder,
            mock.patch.dict(os.environ, {"VQ360_ARTIFACTS_DIR": folder}),
        ):
            with mock.patch.object(vq360, "doctor", return_value=0):
                code, output = captured(vq360.start, args)
        self.assertEqual(code, 2)
        self.assertIn("not distributed by the repository", output)


if __name__ == "__main__":
    unittest.main()
