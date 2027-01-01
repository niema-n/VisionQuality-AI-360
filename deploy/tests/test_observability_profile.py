"""L16.1B: the optional observability profile of the launcher and of the main-stack tool (no container is started)."""

import importlib.util
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
SPEC = importlib.util.spec_from_file_location("vq360_launcher_obs", HERE.parent / "vq360.py")
launcher = importlib.util.module_from_spec(SPEC)
sys.modules["vq360_launcher_obs"] = launcher
SPEC.loader.exec_module(launcher)
STACK = HERE.parents[1] / "services" / "visionquality-frontend" / "deploy" / "l15c_stack.py"


class LauncherProfile(unittest.TestCase):
    def test_compose_call_is_scoped_to_the_deployment_and_keeps_secrets_out_of_arguments(self):
        seen = {}

        def fake_run(command, **kwargs):
            seen["command"], seen["env"] = command, kwargs["env"]
            return subprocess.CompletedProcess(command, 0, "", "")

        cfg = {"VQ360_PREFIX": "vq360demo", "VQ360_PORT_GRAFANA": "3399"}
        with tempfile.TemporaryDirectory() as folder:
            state = Path(folder)
            (state / "secrets").mkdir()
            original = launcher.subprocess.run
            launcher.subprocess.run = fake_run
            try:
                launcher.observability_compose(cfg, state, "up", "-d")
            finally:
                launcher.subprocess.run = original
            secret = (state / "secrets" / "grafana-admin").read_text(encoding="ascii")
        self.assertGreaterEqual(len(secret), 32)  # generated on first use
        self.assertEqual(seen["env"]["VQ360_OBS_PROJECT"], "vq360demo-obs")
        self.assertEqual(seen["env"]["VQ360_SERVICES_NETWORK"], "vq360demo-services")
        self.assertEqual(seen["env"]["VQ360_GRAFANA_PORT"], "3399")
        self.assertNotIn(secret, " ".join(seen["command"]))  # the password is a file path, never an argument
        self.assertEqual(seen["command"][-2:], ["up", "-d"])

    def test_start_flag_is_declared_and_off_by_default(self):
        text = (HERE.parent / "vq360.py").read_text(encoding="utf-8")
        self.assertIn('"--with-observability"', text)
        self.assertIn('action="store_true"', text.split('"--with-observability"')[1][:80])


@unittest.skipUnless(subprocess.run(["docker", "info"], capture_output=True).returncode == 0, "Docker is not reachable")
@unittest.skipUnless(
    (HERE.parents[1] / "evidence/ms02-l15c2d/detector/manifest.json").exists(),
    "the main-stack declaration reads the owner's detector evidence (not part of a clean clone)",
)
class MainStackDeclaration(unittest.TestCase):
    def declared(self, switch: str) -> dict:
        code = (
            "import importlib.util,json,sys;"
            f"s=importlib.util.spec_from_file_location('m',r'{STACK}');m=importlib.util.module_from_spec(s);"
            "sys.modules['m']=m;s.loader.exec_module(m);p=m.projects();"
            "print(json.dumps({'keys':list(p),'obs_files':p.get('obs',{}).get('files',[]),"
            "'ms07_image':p['ms07']['env'].get('MS07_IMAGE')}))"
        )
        out = subprocess.run(
            [sys.executable, "-I", "-X", "utf8", "-c", code],
            capture_output=True, text=True, env={**os.environ, "L15C_OBSERVABILITY": switch}, check=True,
        )
        import json

        return json.loads(out.stdout.splitlines()[-1])

    def test_rollback_switch_removes_the_profile_and_restores_the_ms07_image(self):
        on, off = self.declared("on"), self.declared("off")
        self.assertIn("obs", on["keys"])
        self.assertNotIn("obs", off["keys"])
        self.assertEqual(on["ms07_image"], "vq360-ms07:net12")  # net12 since DEP.3A.2 (API keys, migration 0005)
        self.assertEqual(off["ms07_image"], "vq360-ms07:l15b")


if __name__ == "__main__":
    unittest.main()
