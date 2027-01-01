"""Generation test (needs Docker Compose, starts nothing): the configuration rendered for the launcher's profiles uses
only the repository, the generated state folder and the artifacts folder - no personal path, no shared volume.

  python -m unittest deploy.tests.test_generation -v
"""

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "deploy"))
import vq360  # noqa: E402

CADVISOR_HOST_PATHS = {"/", "/var/run", "/sys", "/var/lib/docker", "/dev/disk"}


class RenderedConfigurationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        docker = vq360.shutil.which("docker") or ""
        if sys.platform.startswith("linux") and docker.startswith("/mnt/"):
            raise unittest.SkipTest(
                "docker is the Windows CLI seen through WSL interop (environment variables are not forwarded): "
                "enable Docker Desktop WSL integration for this distribution, then rerun"
            )
        cls.tmp = tempfile.TemporaryDirectory(prefix="vq360 test dir ")
        base = Path(cls.tmp.name)
        cls.artifacts, cls.state = base / "my artifacts", base / "my state" / "state"
        cls.artifacts.mkdir()
        cls.state.mkdir(parents=True)
        env = {
            "VQ360_ARTIFACTS_DIR": str(cls.artifacts),
            "VQ360_STATE_DIR": str(cls.state),
            "VQ360_PREFIX": "vq360gen",
            "VQ360_PORT_PORTAL": "9801",
            "VQ360_PORT_MS07": "9802",
            "VQ360_SUBNET_BASE": "10.247.42",
        }
        cls.saved = {k: os.environ.get(k) for k in env}
        os.environ.update(env)
        cfg = vq360.config("full")
        cls.net = vq360.engine(cfg)
        cls.mod = cls.net.patched()
        cls.specs = cls.mod.projects()

    @classmethod
    def tearDownClass(cls):
        for key, value in cls.saved.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        cls.tmp.cleanup()

    def rendered(self, key):
        result = self.mod.compose(self.specs[key], "config", "--format", "json")
        self.assertEqual(result.returncode, 0, f"{key}: {result.stderr[-300:]}")
        return json.loads(result.stdout)

    def test_every_project_renders_with_the_configured_prefix_ports_and_paths_with_spaces(self):
        sources, ports, names = set(), set(), set()
        for key in self.specs:
            config = self.rendered(key)
            names.add(config["name"])
            for service_name, service in config["services"].items():
                for mount in service.get("volumes", []) or []:
                    if mount.get("type") != "bind":
                        continue
                    source = mount["source"].replace("\\", "/")
                    if service_name == "cadvisor" and (source.rstrip("/") or "/") in CADVISOR_HOST_PATHS:
                        # optional observability profile: read-only host system paths
                        self.assertTrue(mount.get("read_only"), f"cadvisor mount {source} must be read-only")
                        continue
                    sources.add(source)
                for port in service.get("ports", []) or []:
                    ports.add(int(port["published"]))
        self.assertTrue(all(name.startswith("vq360gen-") for name in names), names)
        self.assertIn(9801, ports)
        self.assertIn(9802, ports)
        self.assertFalse({9543, 9234, 9643, 9334} & ports, "ports of the author's stacks must not appear")
        allowed = [Path(p).as_posix() for p in (ROOT, self.state.parent, self.artifacts)] + [
            tempfile.gettempdir().replace("\\", "/")
        ]
        for source in sources:
            self.assertTrue(
                any(source.startswith(a) for a in allowed),
                f"bind source outside the repository/state/artifacts: {source}",
            )
            self.assertNotIn("/evidence/", source.replace(str(self.artifacts).replace("\\", "/"), ""), source)
            self.assertNotIn("anomalib", source.lower())

    def test_no_volume_or_network_is_shared_with_other_stacks(self):
        for key in self.specs:
            config = self.rendered(key)
            for volume in (config.get("volumes") or {}).values():
                self.assertTrue(
                    not volume.get("external") or str(volume.get("name", "")).startswith("vq360gen-"), volume
                )
            for network in (config.get("networks") or {}).values():
                if network.get("external"):
                    self.assertTrue(network["name"].startswith("vq360gen-"), network)
                    self.assertNotIn("l15", network["name"])

    def test_images_are_local_builds_of_tracked_sources(self):
        for key in self.specs:
            for name, service in self.rendered(key)["services"].items():
                image = service.get("image", "")
                self.assertNotIn("anomalib-studio", image, (key, name))
                if image.startswith(("vq360", "visionquality360")):
                    self.assertTrue(
                        image.endswith(":" + self.net.TAG) or image.startswith("vq360-ms03-minio"), (key, name, image)
                    )

    def test_permanent_services_restart_and_have_healthchecks_but_one_shot_jobs_do_not_restart(self):
        for key, permanent in self.mod.RESTART.items():
            services = self.rendered(key)["services"]
            for name in permanent:
                self.assertEqual(services[name].get("restart"), "unless-stopped", (key, name))
                dockerfile_check = key in {"ms07", "ms03"} or (key, name) == (
                    "ms01",
                    "data",
                )  # HEALTHCHECK is in the image
                self.assertTrue(
                    services[name].get("healthcheck", {}).get("test")
                    or dockerfile_check
                    or services[name].get("image", "").startswith("nginx"),
                    (key, name),
                )
            for name, service in services.items():
                if name not in permanent:
                    self.assertNotEqual(service.get("restart"), "unless-stopped", (key, name))


if __name__ == "__main__":
    unittest.main()
