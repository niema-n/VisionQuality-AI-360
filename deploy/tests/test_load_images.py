"""Offline checks of the kind image loader (no Docker, no cluster)."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "k8s" / "scripts"))
import load_images  # noqa: E402

DIGEST = "83cc137be6094da4a311e2882a048eb15d463ff06250f4c05dd611d27468bdce"


class LoaderTests(unittest.TestCase):
    def test_digest_pinned_reference_gets_the_alias_containerd_resolves(self):
        imported, alias = load_images.alias_for(f"nginx:stable-alpine@sha256:{DIGEST}")
        self.assertEqual(imported, f"docker.io/library/nginx@sha256:{DIGEST}")
        self.assertEqual(alias, f"docker.io/library/nginx:stable-alpine@sha256:{DIGEST}")

    def test_plain_tags_need_no_alias(self):
        self.assertIsNone(load_images.alias_for("vq360-ms07:net12"))
        self.assertIsNone(load_images.alias_for("postgres:17-bookworm"))

    def test_image_references_are_collected_once(self):
        text = "containers:\n  - name: a\n    image: x:1\n  - image: y:2\n    name: b\n    image: x:1\n"
        self.assertEqual(load_images.image_refs(text), ["x:1", "y:2"])


if __name__ == "__main__":
    unittest.main()
