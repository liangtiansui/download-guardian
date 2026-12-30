"""Exercise real Windows sharing semantics on disposable, nonexecutable test data."""

from datetime import datetime
from dataclasses import replace
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

import file_locks as locks
import watcher as w


class FileLockTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.folder = self.root / "steamapps"
        self.path = self.folder / "downloading" / "1551360" / "Fanatec.Devices.dll"
        self.path.parent.mkdir(parents=True)
        self.path.write_bytes(b"test bytes")
        self.log = self.root / "logs/content_log.txt"
        self.log.parent.mkdir()
        self.log.touch()
        self.client = w.Client(self.root / "steam.exe", 9876, int(time.time()) - 300)
        self.game = w.Game(1551360, "Forza Horizon 5", 1, self.folder, 0x612, 39, 500, 1000, 0)

    def line(self):
        stamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        return (
            f"[{stamp}] AppID 1551360 update canceled : Failed updating depot 1551361 "
            f'while writing chunk, offset 1048576 (File Locked) (File locked) "{self.path}"\n'
            f"[{stamp}] AppID 1551360 scheduler finished : removed from schedule "
            f"(result File locked, state 0x612) \n"
        ).encode("utf-8")

    def test_windows_distinguishes_readers_from_blockers(self):
        child = """
import ctypes as c, sys
k=c.WinDLL('kernel32')
k.CreateFileW.restype=c.c_void_p
h=k.CreateFileW(sys.argv[1], 0x80000000, int(sys.argv[2]), None,3,0,None)
assert h!=c.c_void_p(-1).value
print('ready',flush=True)
sys.stdin.readline()
k.CloseHandle(c.c_void_p(h))
"""
        for share, blocked in [(1, True), (7, False)]:
            with subprocess.Popen(
                [sys.executable, "-B", "-c", child, str(self.path), str(share)],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                text=True,
                creationflags=subprocess.CREATE_NO_WINDOW,
            ) as p:
                try:
                    self.assertEqual(p.stdout.readline().strip(), "ready")
                    self.assertIn(p.pid, locks.owners(self.path))
                    self.assertIn("python", locks.processes({p.pid})[p.pid].lower())
                    with self.assertLogs("steam_watcher", "INFO") as records:
                        self.assertEqual(
                            bool(locks.inspect_lock(self.game, self.path, "模拟冲突")), blocked
                        )
                    self.assertIn(str(p.pid), records.output[0])
                    self.assertNotIn(self.path.name, records.output[0])
                    self.assertNotIn(str(self.folder), records.output[0])
                finally:
                    p.communicate("\n", timeout=5)
            self.assertEqual(locks.sharing_status(self.path), 0)
            self.assertEqual(self.path.read_bytes(), b"test bytes")

    def test_scope_and_paths(self):
        line = self.line().splitlines()[0]
        self.assertEqual(locks.failure(line, self.game.app)[1], self.path)
        self.assertIsNone(locks.failure(line.replace(b"1551360", b"9999999"), self.game.app))
        self.assertEqual(
            locks.failure(line.replace(b"Fanatec.Devices.dll", b"unknown.dll"), self.game.app)[1].name,
            "unknown.dll",
        )
        with patch.object(locks, "_open") as op:
            self.assertFalse(locks.inspect_lock(self.game, self.root / self.path.name, "测试"))
            op.assert_not_called()

    def test_live_capture_ignores_history_then_sees_new_error(self):
        self.log.write_bytes(self.line())
        seen = threading.Event()
        capture = locks.LockCapture(lambda: True)
        try:
            with patch.object(locks, "inspect_lock", side_effect=lambda *args: seen.set()) as inspect:
                capture.select(self.client, self.game, self.log.stat().st_size)
                self.assertFalse(seen.wait(0.6))
                with self.log.open("ab") as f:
                    f.write(self.line())
                self.assertTrue(seen.wait(3))
                inspect.assert_called_once()
                source, target, stage = inspect.call_args.args
                self.assertEqual(
                    (source.app, source.folder, target, stage),
                    (self.game.app, self.folder, self.path, "报错现场"),
                )
        finally:
            capture.close()

    def test_nested_download_and_installed_paths_for_other_games(self):
        game = replace(self.game, app=987, installdir="Other Game")
        for tree in ("common/Other Game", "downloading/987"):
            file = self.folder / tree / "assets" / "打包文件.pak"
            file.parent.mkdir(parents=True)
            file.write_bytes(b"data")
            line = self.line().splitlines()[0].replace(str(self.path).encode(), str(file).encode())
            line = line.replace(b"AppID 1551360", b"AppID 987")
            self.assertEqual(locks.failure(line, game.app)[1], file)
            self.assertTrue(locks.verified(game, file))
            self.assertFalse(locks.verified(self.game, file))
            self.assertFalse(locks.verified(game, file.parent))

    def test_never_queries_device_network_links_or_traversal(self):
        backup_link = self.path.with_suffix(".link")
        backup_link.hardlink_to(self.path)
        with patch.object(locks, "_open") as op:
            for suspect in [
                Path(r"\\server\game\unknown.bin"),
                Path(r"\\?\C:\temp\file.txt"),
                self.path.parent / ".." / self.path.parent.name / self.path.name,
                self.path.with_suffix(".dll:stream"),
                self.path,
                backup_link,
            ]:
                with self.subTest(path=suspect):
                    self.assertFalse(locks.inspect_lock(self.game, suspect, "check"))
            self.assertFalse(
                locks.inspect_lock(
                    replace(self.game, installdir="../other"),
                    self.folder / "common/../other/test",
                    "check",
                )
            )
            op.assert_not_called()

    def test_read_only_preview_cannot_query_processes(self):
        self.log.write_bytes(self.line())
        with (
            patch.object(w, "steam", return_value=self.client),
            patch.object(w, "games", return_value={self.game.app: self.game}),
            patch.object(w, "resume") as resume,
            patch.object(locks, "inspect_lock") as inspect,
        ):
            self.assertEqual(w.Watcher().check(live=False, auto_resume=True).state, "可以重试")
            inspect.assert_not_called()
            resume.assert_not_called()

    def test_observe_only_shows_local_evidence_without_resume(self):
        self.log.write_bytes(self.line())
        with (
            patch.object(w, "steam", return_value=self.client),
            patch.object(w, "games", return_value={self.game.app: self.game}),
            patch.object(w, "resume") as resume,
            patch.object(
                locks, "inspect_lock", return_value=locks.Evidence(True, "example.exe (PID 34)")
            ),
        ):
            result = w.Watcher().check(auto_resume=False)
            self.assertEqual(result.state, "等待确认")
            self.assertIn("example.exe", result.diagnosis)
            self.assertFalse(result.keep_awake)
            resume.assert_not_called()

    def test_pause_on_conflict_and_resume_after_release(self):
        self.log.write_bytes(self.line())
        watcher = w.Watcher()
        with (
            patch.object(w, "steam", return_value=self.client),
            patch.object(w, "games", return_value={1551360: self.game}),
            patch.object(w, "resume") as resume,
            patch.object(locks, "inspect_lock", side_effect=[True, False]),
        ):
            self.assertEqual(watcher.check(auto_resume=True).state, "等待文件释放")
            resume.assert_not_called()
            self.assertEqual(watcher.check(auto_resume=True).state, "已请求续传")
            resume.assert_called_once_with(self.client, self.game)


if __name__ == "__main__":
    unittest.main()
