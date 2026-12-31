"""Exercise only fabricated script files under a disposable project directory."""

import hashlib
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
from zipfile import ZipFile

import package_scripts as pkg


class ScriptPackagingTests(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve() / "sample-build"
        self.dist = self.root / "dist"
        self.dist.mkdir(parents=True)
        for names in pkg.SOURCES.values():
            for name in names:
                path = self.root / name
                path.parent.mkdir(exist_ok=True)
                path.write_bytes(("sample content for " + name).encode("utf-8"))

    def test_exact_entries_checksums_and_repeatability(self):
        for name in (
            "guardian.log",
            "settings.json",
            "old.exe",
            "powershell/debug.ps1",
            "dist/test.zip",
        ):
            (self.root / name).write_text("unrelated")
        expected = {
            pkg.PYTHON: {
                "steam_guard.pyw",
                "guardian.py",
                "watcher.py",
                "queue_session.py",
                "file_locks.py",
                "display.py",
                "tray.py",
                "Start.cmd",
                "README.md",
                "README.en.md",
                "BUILDING.md",
                "BUILDING.en.md",
                "guard.ico",
            },
            pkg.POWERSHELL: {
                "Engine.ps1",
                "Guardian.ps1",
                "Start.cmd",
                "README.md",
                "README.en.md",
                "BUILDING.md",
                "BUILDING.en.md",
                "guard.ico",
            },
        }
        paths = pkg.package(self.root)
        self.assertEqual(len(paths), 4)
        for edition, names in expected.items():
            path = self.dist / (edition + ".zip")
            with ZipFile(path) as z:
                self.assertIsNone(z.testzip())
                self.assertEqual(z.namelist(), sorted(f"{edition}/{name}" for name in names))
                launcher = "powershell/Start.cmd" if edition == pkg.POWERSHELL else "Start.cmd"
                self.assertEqual(z.read(edition + "/Start.cmd"), (self.root / launcher).read_bytes())
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
            self.assertEqual(
                path.with_suffix(".zip.sha256").read_bytes(), f"{digest}  {path.name}\n".encode("ascii")
            )
        original = [path.read_bytes() for path in paths]
        os.utime(self.root / "README.md", (1234567890, 1234567890))
        self.assertEqual(original, [path.read_bytes() for path in pkg.package(self.root)])

    def test_powershell_only_does_not_read_python_or_overwrite_app(self):
        (self.root / "steam_guard.pyw").unlink()
        existing = self.dist / "DownloadGuardian-App-win64.zip"
        existing.write_bytes(b"keep")
        result = pkg.package(self.root, powershell_only=True)
        self.assertEqual(
            [path.name for path in result], [pkg.POWERSHELL + ext for ext in (".zip", ".zip.sha256")]
        )
        self.assertEqual(existing.read_bytes(), b"keep")
        self.assertFalse((self.dist / (pkg.PYTHON + ".zip")).exists())

    def test_private_data_and_embedded_paths_are_blocked_before_publication(self):
        with patch.dict(os.environ, {"USERNAME": "Sample-Person-01234"}):
            for blob in (
                b"notes by SAMPLE-Person-01234",
                self.root.as_posix().upper().encode("utf-8"),
                str(self.root).replace("\\", "\\\\").encode("utf-8"),
                b"X" + str(self.root).encode("utf-16-le"),
            ):
                with self.subTest(data=blob):
                    (self.root / "powershell/Guardian.ps1").write_bytes(blob)
                    with self.assertRaisesRegex(ValueError, "Local "):
                        pkg.package(self.root)
                    self.assertEqual(list(self.dist.iterdir()), [])

    def test_missing_input_preserves_last_good_archive(self):
        old = self.dist / (pkg.PYTHON + ".zip")
        old.write_bytes(b"last known good")
        (self.root / "powershell/Engine.ps1").unlink()
        with self.assertRaises(FileNotFoundError):
            pkg.package(self.root)
        self.assertEqual(old.read_bytes(), b"last known good")

    def test_reject_hard_link_to_unlisted_file(self):
        icon = self.root / "guard.ico"
        icon.unlink()
        secret = self.root / "local.log"
        secret.write_bytes(b"private")
        icon.hardlink_to(secret)
        with self.assertRaisesRegex(ValueError, "regular, unlinked"):
            pkg.package(self.root)
