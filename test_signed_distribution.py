"""Tamper drills. Only trusted, locally regenerated launchers are invoked in verify mode."""

from __future__ import annotations

from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless
from unittest.mock import patch
import hashlib
import shutil
import zipfile

import guardian
import release as r


class StartupGuardTests(TestCase):
    def test_packaged_login_uses_guarded_launcher(self):
        with patch.object(guardian, "__file__", r"C:\New Folder\app\guardian.py"):
            cmd = guardian.startup_command()
        self.assertIn(r'""C:\New Folder\Start.cmd" --background"', cmd)
        self.assertNotIn("pythonw.exe", cmd)

    def test_public_fingerprint(self):
        import base64

        self.assertEqual(
            hashlib.sha256(base64.b64decode(r.PUBLISHER, validate=True)).hexdigest(), r.FINGERPRINT
        )

    def test_start_is_after_signature_and_tree_validation(self):
        with TemporaryDirectory() as td:
            for edition in r.PACKAGES:
                path = Path(td) / "Start.cmd"
                r.launcher(path, edition)
                text = path.read_text("ascii")
                self.assertLess(text.index("VerifyData"), text.index("[Diagnostics.Process]::Start"))
                self.assertLess(
                    text.index("Missing package files"), text.index("[Diagnostics.Process]::Start")
                )
                self.assertNotIn("ExecutionPolicy", text)


@skipUnless(r.OUTPUT.is_dir(), "Build signed editions first")
class DistributionTests(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory(prefix="Guardian test ")
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def unpack(self, kind):
        name, filename = r.PACKAGES[kind]
        with zipfile.ZipFile(r.OUTPUT / filename) as z:
            self.assertTrue(
                all(n.startswith(name + "/") and ".." not in Path(n).parts for n in z.namelist())
            )
            z.extractall(self.root)
        folder = self.root / name
        generated = self.root / "known.cmd"
        r.launcher(generated, kind)
        self.assertEqual(generated.read_bytes(), (folder / "Start.cmd").read_bytes())
        return folder

    def test_intact_and_modified_downloads(self):
        cmd = self.root / "Verify-Download.cmd"
        r.launcher(cmd, "RELEASE", r.OUTPUT / "RELEASE.sha256")
        self.assertEqual(cmd.read_bytes(), (r.OUTPUT / cmd.name).read_bytes())
        for _, name in r.PACKAGES.values():
            shutil.copyfile(r.OUTPUT / name, self.root / name)
        r.verify_cmd(cmd)
        for _, name in r.PACKAGES.values():
            path = self.root / name
            with path.open("ab") as f:
                f.write(b"test-only")
            # A forged neighboring checksum must not be used in place of the signature.
            path.with_suffix(".zip.sha256").write_text(r.digest(path) + "  " + name)
            r.verify_cmd(cmd, accept=False)
            shutil.copyfile(r.OUTPUT / name, path)

    def test_valid_edition_launch_checks(self):
        for kind in r.PACKAGES:
            r.verify_cmd(self.unpack(kind) / "Start.cmd")

    def test_altered_script_and_rewritten_manifest(self):
        folder = self.unpack("LITE")
        victim = folder / "Engine.ps1"
        old = r.digest(victim)
        victim.write_bytes(victim.read_bytes() + b"\r\n# changed for test")
        manifest = folder / "FILES.sha256"
        manifest.write_bytes(manifest.read_bytes().replace(old.encode(), r.digest(victim).encode()))
        r.verify_cmd(folder / "Start.cmd", accept=False)

    def test_app_injected_native_file(self):
        folder = self.unpack("APP")
        (folder / "runtime" / "DLLs" / "unexpected.dll").write_bytes(b"inert test only")
        r.verify_cmd(folder / "Start.cmd", accept=False)

    def test_app_altered_runtime(self):
        folder = self.unpack("APP")
        (folder / "runtime" / "python312.dll").write_bytes(b"inert test only")
        r.verify_cmd(folder / "Start.cmd", accept=False)

    def test_missing_lite_engine(self):
        folder = self.unpack("LITE")
        (folder / "Engine.ps1").unlink()
        r.verify_cmd(folder / "Start.cmd", accept=False)

    def test_invalid_signature(self):
        folder = self.unpack("LITE")
        (folder / "FILES.sha256.sig").write_bytes(bytes(64))
        r.verify_cmd(folder / "Start.cmd", accept=False)

    def test_cross_edition_substitution(self):
        folder = self.unpack("LITE")
        other = self.unpack("APP")
        for name in ("FILES.sha256", "FILES.sha256.sig"):
            shutil.copyfile(other / name, folder / name)
        r.verify_cmd(folder / "Start.cmd", accept=False)

    def test_hidden_extra_file(self):
        import ctypes

        folder = self.unpack("LITE")
        extra = folder / "hidden.txt"
        extra.write_text("test")
        self.assertTrue(ctypes.windll.kernel32.SetFileAttributesW(str(extra), 2))
        r.verify_cmd(folder / "Start.cmd", accept=False)
