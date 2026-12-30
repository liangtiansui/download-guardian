"""Tests do not install dependencies, launch Steam, or start the watcher."""

from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from zipfile import ZipFile

import build_windows as build


class PortableTests(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.work = Path(tmp.name)
        self.folder = self.work / build.APP
        for name in build.REQUIRED:
            p = self.folder / name
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes((build.ROOT / "guard.ico").read_bytes() if name.endswith(".ico") else b"test")

    def test_zip_is_stable_and_excludes_neighbouring_files(self):
        (self.work / "guardian.log").write_text("private")
        bundle = build.check_files(self.folder)
        out = self.work / build.ZIP_NAME
        build.make_zip(self.folder, bundle, out)
        first = out.read_bytes()
        for p in bundle:
            p.touch()
        build.make_zip(self.folder, bundle, out)
        self.assertEqual(first, out.read_bytes())
        with ZipFile(out) as contents:
            expected = {build.APP + "/" + name for name in build.REQUIRED}
            self.assertEqual(set(contents.namelist()), expected)

    def test_block_private_data(self):
        for leaf in (
            "settings.json",
            "guardian.log",
            "test_watcher.py",
            "appmanifest_123.acf",
            "local.lnk",
        ):
            with self.subTest(leaf=leaf):
                p = self.folder / leaf
                p.touch()
                with self.assertRaisesRegex(RuntimeError, "Unexpected distribution"):
                    build.check_files(self.folder)
                p.unlink()

    def test_reject_incomplete_runtime(self):
        (self.folder / "_internal/_tkinter.pyd").unlink()
        with self.assertRaisesRegex(RuntimeError, "Missing runtime"):
            build.check_files(self.folder)

    def test_check_icon(self):
        (self.folder / "_internal/guard.ico").write_bytes(b"placeholder")
        with self.assertRaisesRegex(RuntimeError, "icon"):
            build.check_files(self.folder)
