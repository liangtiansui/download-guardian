"""Offline build-integrity checks. Fixtures never execute code from the staged package."""

import hashlib
import json
import os
from pathlib import Path
import stat
import tempfile
import unittest
from unittest.mock import patch

import build_portable as build


class RuntimeIntegrityTests(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name).resolve()
        self.stage = self.root / "stage"
        self.stage.mkdir()
        for rel in build.APP_SOURCES:
            dest = self.stage / rel
            dest.parent.mkdir(exist_ok=True)
            dest.write_bytes(b"sample")
        self.runtime = self.stage / "runtime"
        self.runtime.mkdir()
        self.dll = self.runtime / "python312.dll"
        self.dll.write_bytes(b"sample")
        self.pin = hashlib.sha256(b"python312.dll\0" + hashlib.sha256(b"sample").digest()).hexdigest()

    def test_runtime_rejects_replaced_renamed_or_extra_content(self):
        with patch.object(build, "RUNTIME_SHA256", self.pin):
            runtime = {self.dll.name: self.dll}
            build._check_runtime(runtime)
            for tampered in ({}, {"other.dll": self.dll}, {**runtime, "tcl/new.tcl": self.dll}):
                with self.subTest(tree=tampered.keys()), self.assertRaisesRegex(ValueError, "runtime"):
                    build._check_runtime(tampered)
            self.dll.write_bytes(b"changed")
            with self.assertRaisesRegex(ValueError, "runtime"):
                build._check_runtime(runtime)

    def test_unknown_file_rejected_before_any_process_runs(self):
        with patch.object(build.subprocess, "run") as run:
            for relative in ("app/new.pyd", "plugin.dll", "app/__init__.py", "extra.cmd"):
                path = self.stage / relative
                path.write_bytes(b"unexpected")
                with (
                    self.subTest(name=relative),
                    self.assertRaisesRegex(ValueError, "application files"),
                ):
                    build.validate(self.stage)
                path.unlink()
            run.assert_not_called()

    def test_runtime_verification_is_not_limited_to_native_extensions(self):
        with patch.object(build, "RUNTIME_SHA256", self.pin), patch.object(build, "ROOT", self.root):
            for source in build.APP_SOURCES.values():
                (self.root / source).write_bytes(b"sample")
            # The signed release builder generates a different Start.cmd for each edition.
            (self.stage / "Start.cmd").write_bytes(b"generated")
            build._verify_tree(self.stage)
            (self.runtime / "unexpected.tcl").write_text("extra", encoding="utf8")
            with self.assertRaisesRegex(ValueError, "runtime"):
                build._verify_tree(self.stage)
            (self.stage / "app/watcher.py").write_bytes(b"changed")
            with self.assertRaisesRegex(ValueError, "Application file changed"):
                build._verify_tree(self.stage)

    def test_reject_hardlinks_and_reparse_points(self):
        link = self.stage / "other.dll"
        os.link(self.dll, link)
        with self.assertRaisesRegex(ValueError, "Unsafe build input"):
            list(build._walk(self.stage))
        link.unlink()
        with patch.object(Path, "lstat") as probe:
            probe.return_value.st_mode = stat.S_IFDIR
            probe.return_value.st_file_attributes = stat.FILE_ATTRIBUTE_REPARSE_POINT
            with self.assertRaisesRegex(ValueError, "Unsafe build input"):
                build._checked(self.runtime, directory=True)

    def test_reject_prepopulated_runtime(self):
        with self.assertRaises(FileExistsError):
            build.copy_runtime(self.root, self.runtime)

    def test_exact_binary_list_and_complete_verifier_result_required(self):
        files = {name: self.runtime / name for name in build.PE_NAMES}
        with patch.object(build.subprocess, "run") as run:
            with self.assertRaisesRegex(ValueError, "native runtime"):
                build._check_signatures({**files, "extra.DLL": self.dll})
            run.assert_not_called()
            run.return_value.stdout = b"pythonw.exe\r\n"
            with self.assertRaisesRegex(ValueError, "Incomplete Authenticode"):
                build._check_signatures(files)
            request = json.loads(run.call_args.kwargs["env"]["DG_CHECK_PATHS"])
            self.assertEqual(set(request), set(files))
            self.assertTrue(run.call_args.kwargs["check"])
            run.return_value.stdout = "\r\n".join(sorted(files)).encode("ascii")
            build._check_signatures(files)


if __name__ == "__main__":
    unittest.main()
