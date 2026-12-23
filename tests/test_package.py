# SPDX-License-Identifier: GPL-3.0-or-later
"""Offline tests for QGIS plugin distribution."""

import unittest
from configparser import ConfigParser
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from scripts.package_plugin import build


class PackageTest(unittest.TestCase):
    def test_build_is_reproducible_and_has_a_single_plugin_root(self) -> None:
        with TemporaryDirectory() as directory:
            root = Path(directory)
            first = build(root / "first")
            second = build(root / "second")
            self.assertEqual(first.read_bytes(), second.read_bytes())
            with ZipFile(first) as archive:
                entries = archive.namelist()
                self.assertIsNone(archive.testzip())
                self.assertEqual(entries, sorted(set(entries)))
                self.assertTrue(all(name.startswith("plotscout/") for name in entries))
                for name in ("__init__.py", "metadata.txt", "icon.svg", "LICENSE", "README.md", "ui/icons/check.svg"):
                    self.assertIn(f"plotscout/{name}", entries)
                for name in entries:
                    if name.endswith(".py"):
                        compile(archive.read(name), name, "exec")

    def test_candidate_metadata_and_bundled_release_notes_agree(self) -> None:
        with TemporaryDirectory() as directory:
            candidate = build(Path(directory))
            self.assertLess(candidate.stat().st_size, 25_000_000)
            with ZipFile(candidate) as archive:
                metadata = ConfigParser()
                metadata.read_string(archive.read("plotscout/metadata.txt").decode())
                version = metadata["general"]["version"]
                notes = archive.read("plotscout/CHANGELOG.md").decode()
                self.assertEqual(candidate.name, f"plotscout-{version}.zip")
                self.assertIn(f"## {version}", notes.splitlines())
                self.assertIn("plotscout/docs/releasing.md", archive.namelist())
