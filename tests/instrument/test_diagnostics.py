import hashlib
import json
from pathlib import Path
import tempfile
import unittest
import zipfile

from flakefinder.diagnostics.diagnostics import bundle


class DiagnosticTests(unittest.TestCase):
    def test_bundle_default_excludes_tiffs_full_includes_and_hashes_match(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            source = root/"session"
            source.mkdir()
            (source/"image.tif").write_bytes(b"fixture bytes")
            (source/"failure.json").write_text('{"error":"fixture failure"}')
            (source/"console.txt").write_text("console")
            bundle(source,root/"reports.zip")
            with zipfile.ZipFile(root/"reports.zip") as archive:
                self.assertNotIn("image.tif",archive.namelist())
                self.assertIn("console.txt",archive.namelist())
                self.assertIn("fixture failure",archive.read("SESSION_SUMMARY.md").decode())
            bundle(source,root/"complete.zip",True)
            with zipfile.ZipFile(root/"complete.zip") as archive:
                inventory = json.loads(archive.read("BUNDLE_INVENTORY.json"))
                for item in inventory["files"]:
                    self.assertEqual(hashlib.sha256(archive.read(item["path"])).hexdigest(),item["sha256"])
                self.assertIn("image.tif",archive.namelist())
            self.assertTrue((source/"image.tif").exists())
            with self.assertRaises(FileExistsError):
                bundle(source,root/"reports.zip")
            with self.assertRaises(ValueError):
                bundle(source,source/"self.zip")
