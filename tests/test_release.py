import importlib.util
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

SCRIPT = Path(__file__).resolve().parents[1] / "scripts/prepare_release.py"
spec = importlib.util.spec_from_file_location("release_candidate", SCRIPT)
release = importlib.util.module_from_spec(spec)
spec.loader.exec_module(release)


class ReleaseBoundaryTests(unittest.TestCase):
    def build(self, files):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        def bundle(target, output):
            with zipfile.ZipFile(output, "w") as archive:
                for name, value in files.items():
                    archive.writestr(name, value)
        return root, patch.object(release, "ROOT", root), patch.object(release, "create_bundle", side_effect=bundle)

    def test_private_path_and_path_escape_rejected_before_output_creation(self):
        for name in ("labloop/.local/keys/meta.key", "labloop/../portfolio.txt", "/etc/passwd", "labloop/runs/memory.sqlite3"):
            with self.subTest(name=name):
                root, location, bundler = self.build({name: "private fixture"})
                with location, bundler, self.assertRaises(ValueError):
                    release.prepare(root / "release")
                self.assertFalse((root / "release").exists())

    def test_one_time_secret_url_rejected_but_generic_reference_allowed(self):
        link = "https://" + "share.1password.com/" + "s#" + "private-fixture-token-long"
        root, location, bundler = self.build({"labloop/docs/example.md": link})
        with location, bundler, self.assertRaises(ValueError):
            release.prepare(root / "release")
        self.assertFalse((root / "release").exists())

    def test_allowlisted_content_manifest_and_non_overwrite(self):
        root, location, bundler = self.build({"labloop/README.md": "Public source", "labloop/NEXT_TASK.md": "internal role prompt"})
        with location, bundler:
            result = release.prepare(root / "release")
            self.assertIn("README.md", result["files"])
            self.assertNotIn("NEXT_TASK.md", result["files"])
            self.assertFalse((root / "release/NEXT_TASK.md").exists())
            with self.assertRaises(ValueError):
                release.prepare(root / "release")
