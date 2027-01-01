# ruff: noqa: E501
"""The workflow policy check refuses unpinned actions, write permissions, secrets in run steps and publication."""

import importlib.util
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
SPEC = importlib.util.spec_from_file_location("check_workflows", HERE.parent / "check_workflows.py")
module = importlib.util.module_from_spec(SPEC)
sys.modules["check_workflows"] = module
SPEC.loader.exec_module(module)
PINNED = "actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1"
GOOD = f"""
name: ok
on: [pull_request]
permissions: {{}}
jobs:
  build:
    runs-on: ubuntu-24.04
    timeout-minutes: 5
    permissions:
      contents: read
    steps:
      - uses: {PINNED}
        with:
          persist-credentials: false
      - run: echo hello
"""


def problems(text: str, name: str = "ci.yml") -> list[str]:
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / name
        path.write_text(text, encoding="utf-8")
        return module.check_file(path)


class Policy(unittest.TestCase):
    def test_a_compliant_workflow_passes(self):
        self.assertEqual(problems(GOOD), [])

    def test_tag_instead_of_sha_is_refused(self):
        self.assertTrue(any("not pinned" in p for p in problems(GOOD.replace(PINNED, "actions/checkout@v4"))))

    def test_missing_permissions_and_write_access_are_refused(self):
        self.assertTrue(any("no top-level permissions" in p for p in problems(GOOD.replace("permissions: {}\n", ""))))
        self.assertTrue(any("read-only" in p for p in problems(GOOD.replace("contents: read", "contents: write"))))

    def test_checkout_must_not_persist_credentials(self):
        self.assertTrue(any("persist-credentials" in p for p in problems(GOOD.replace("persist-credentials: false", "persist-credentials: true"))))

    def test_secret_and_untrusted_context_in_run_are_refused(self):
        self.assertTrue(any("secret" in p for p in problems(GOOD.replace("echo hello", "echo ${{ secrets.TOKEN }}"))))
        self.assertTrue(any("untrusted" in p for p in problems(GOOD.replace("echo hello", "echo ${{ github.event.pull_request.title }}"))))

    def test_dangerous_triggers_and_missing_timeout_are_refused(self):
        self.assertTrue(any("pull_request_target" in p for p in problems(GOOD.replace("[pull_request]", "[pull_request_target]"))))
        self.assertTrue(any("timeout" in p for p in problems(GOOD.replace("    timeout-minutes: 5\n", ""))))

    def test_release_workflow_is_manual_and_publishes_nothing(self):
        release = GOOD.replace("[pull_request]", "[workflow_dispatch]")
        self.assertEqual(problems(release, "release-manual.yml"), [])
        self.assertTrue(any("publication" in p for p in problems(release.replace("echo hello", "docker push x"), "release-manual.yml")))
        self.assertTrue(any("workflow_dispatch only" in p for p in problems(GOOD, "release-manual.yml")))

    def test_unpinned_container_image_is_refused(self):
        self.assertTrue(any("digest" in p for p in problems(GOOD.replace("echo hello", "docker run --rm alpine:3.20 true"))))
        pinned = "docker run --rm alpine:3.20@sha256:" + "a" * 64 + " true"
        self.assertEqual(problems(GOOD.replace("echo hello", pinned)), [])

    def test_command_text_that_looks_like_an_image_is_not_mistaken_for_one(self):
        command = "docker run --rm --entrypoint sh -v a:/b:ro vq360-x -c 'python -m pytest -p no:cacheprovider'"
        self.assertEqual(module.run_images(command), ["vq360-x"])
        self.assertEqual(problems(GOOD.replace("echo hello", command)), [])


if __name__ == "__main__":
    unittest.main()
