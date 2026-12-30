"""Offline tests. Only temporary synthetic libraries and a fake Steam client are used."""

from dataclasses import replace
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
import time
import unittest
from unittest.mock import patch

import watcher as w


class WatcherTests(unittest.TestCase):
    def setUp(self):
        scratch = TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name) / "模拟 Steam"
        self.second = Path(scratch.name) / "游戏库 2"
        self.libraries = (self.root, self.second)
        for library in self.libraries:
            (library / "steamapps").mkdir(parents=True)
        (self.root / "logs").mkdir()
        self.log = self.root / "logs/content_log.txt"
        self.log.touch()
        self.vdf = self.root / "steamapps/libraryfolders.vdf"
        entries = []
        for index, library in enumerate(self.libraries):
            path = str(library).replace("\\", "\\\\")
            entries.append(f'"{index}"\n{{\n"path" "{path}"\n"apps"\n{{\n"101" "123"\n}}\n}}')
        self.vdf.write_text('"libraryfolders"\n{\n' + "\n".join(entries) + "\n}", encoding="utf-8-sig")
        self.now = int(datetime(2026, 6, 1, 14, 0).timestamp())
        self.client = w.Client(self.root / "steam.exe", 41, self.now - 7200)
        self.get_client = self.mock(w, "steam", return_value=self.client)
        self.updating = self.mock(w, "updating", return_value=False)
        self.popen = self.mock(w.subprocess, "Popen")
        self.resume = self.mock(w, "resume")
        self.clock = self.mock(w, "time", wraps=time)
        self.clock.time.side_effect = lambda: self.now
        self.watch = w.Watcher()
        self.acf()

    def mock(self, obj, attr, **kwargs):
        patcher = patch.object(obj, attr, **kwargs)
        self.addCleanup(patcher.stop)
        return patcher.start()

    def tearDown(self):
        self.popen.assert_not_called()

    def acf(
        self,
        app=101,
        library=1,
        *,
        flags=0x612,
        result=39,
        done=2552992016,
        total=174691384560,
        scheduled=0,
    ):
        path = self.libraries[library] / "steamapps" / f"appmanifest_{app}.acf"
        path.write_text(
            f'''"AppState"
{{
    "appid" "{app}"
    "name" "模拟游戏 {app}"
    "StateFlags" "{flags}"
    "UpdateResult" "{result}"
    "BytesToDownload" "{total}"
    "BytesDownloaded" "{done}"
    "ScheduledAutoUpdate" "{scheduled}"
    "DlcDownloads"
    {{
        "BytesDownloaded" "0"
        "BytesToDownload" "12"
    }}
}}
''',
            encoding="utf-8-sig",
        )
        return path

    def line(self, message, app=101, *, age=90, end=True):
        stamp = datetime.fromtimestamp(self.now - age).isoformat(sep=" ")
        prefix = f"AppID {app} " if app is not None else ""
        with self.log.open("ab") as out:
            out.write(f"[{stamp}] {prefix}{message}".encode("utf-8"))
            if end:
                out.write(b"\r\n")

    def finish(self, reason="File locked", app=101, mode="removed from schedule", state="612", **kwargs):
        self.line(f"scheduler finished : {mode} (result {reason}, state 0x{state}) ", app, **kwargs)

    def check(self, **kwargs):
        kwargs.setdefault("auto_resume", True)
        return self.watch.check(**kwargs)

    def test_cross_library_dlc_and_bad_manifest(self):
        self.acf(202, library=0)
        self.acf(303).write_text('"AppState"\n{\n"appid" "222"', encoding="utf-8")
        self.acf(404).write_text('"AppState"\n{\n"appid" "404"\n', encoding="utf-8")
        games = w.games(self.root)
        self.assertEqual(set(games), {101, 202})
        self.assertEqual((games[101].volume, games[202].volume), (1, 0))
        self.assertEqual(games[101].folder, self.second / "steamapps")
        self.assertEqual((games[101].done, games[101].total), (2552992016, 174691384560))
        self.assertEqual(games[101].name, "模拟游戏 101")

    def test_ambiguous_duplicate_game_is_skipped(self):
        self.acf(101, library=0)
        self.finish()
        self.check()
        self.assertNotIn(101, w.games(self.root))
        self.resume.assert_not_called()

    def test_file_lock_followed_by_automatic_pause_is_retried(self):
        self.line(
            'update canceled : Failed updating depot 123 (File Locked) (File locked) "example.dll"'
        )
        self.line("App update changed : Running Update,Downloading,Staging,Stopping,")
        self.line("App update changed : None")
        self.line("state changed : Update Required,Update Optional,Update Paused,Update Started,")
        self.finish()
        self.line("Current download rate: 4.633 Mbps", app=None, age=20)
        status = self.check()
        self.resume.assert_called_once_with(self.client, w.games(self.root)[101])
        self.assertEqual(status.sent, 1)
        self.assertEqual(status.game.volume, 1)
        self.assertFalse(self.watch.retries[101].confirmed)

    def test_manual_pause_overrides_previous_error(self):
        self.finish(age=150)
        self.line("update canceled : Disabled (Suspended)")
        self.line("App update changed : Running Update,Stopping,")
        self.line("state changed : Update Required,Update Queued,Update Started, (Suspended)")
        self.finish("Suspended", mode="staying in schedule", state="41a")
        self.check()
        self.assertEqual(self.watch.history.latest[101].kind, "paused")
        self.resume.assert_not_called()

    def test_user_canceled_or_paused_is_never_resumed(self):
        for reason in ("Canceled", "Cancelled", "Suspended", "User canceled", "Paused"):
            with self.subTest(reason=reason):
                self.finish(reason)
                self.check()
                self.resume.assert_not_called()
        self.finish()
        self.line("state changed : Update Required,Update Paused,Update Started,")
        self.check()
        self.resume.assert_not_called()

    def test_disk_errors_permissions_and_unknown_errors_are_not_retried(self):
        for reason in (
            "Disk write failure",
            "Disk read failure",
            "Not enough disk space",
            "Missing file privileges",
            "Corrupt disk",
            "Corrupt update files",
            "Still busy",
            "Some future Steam error",
        ):
            with self.subTest(reason=reason):
                self.finish(reason)
                self.check()
                self.resume.assert_not_called()

    def test_newer_work_or_queue_supersedes_a_stale_failure(self):
        for msg in (
            "App update changed : Running Update,Staging,",
            "App update changed : Running Update,Validating,",
            "App update changed : Running Update,Preallocating,",
            "App update changed : Running Update,Committing,",
            "App update changed : Running Update,Downloading,Staging,",
            "App update changed : Running Update,Stopping,",
            "scheduler update : Priority First, update disabled for 0 seconds",
            "state changed : Update Required,Update Queued,Update Started,",
        ):
            with self.subTest(msg=msg):
                self.finish()
                self.line(msg, age=60)
                self.line("Current download rate: 0.000 Mbps", app=None, age=40)
                self.check()
                self.resume.assert_not_called()

    def test_other_active_download_is_not_interrupted(self):
        self.acf(202, library=0, flags=0x100502, result=0)
        self.line("App update changed : Running Update,Downloading,Staging,", app=202, age=60)
        self.finish()
        self.line("Current download rate: 80.000 Mbps", app=None, age=5)
        self.assertEqual(self.check().game.app, 202)
        self.resume.assert_not_called()
        self.finish("No Error", app=202, state="c", age=1)
        self.acf(202, library=0, flags=0x4, result=0, done=0, total=0)
        self.check()
        self.resume.assert_called_once()
        self.assertEqual(self.resume.call_args.args[1].app, 101)

    def test_network_failure_obeys_steam_delay(self):
        self.acf(flags=0x41A, result=3)
        self.line("update canceled : No Details (No connection)", age=10)
        self.line(
            "state changed : Update Required,Update Started, (Update delayed for 300 secs)", age=10
        )
        self.finish("No connection", state="41a", age=10)
        self.check()
        self.assertEqual(self.watch.history.latest[101].delay, 300)
        self.now += 289
        self.check()
        self.resume.assert_not_called()
        self.now += 1
        self.check()
        self.resume.assert_called_once()

    def test_retry_only_after_steam_removes_network_failure_from_schedule(self):
        self.acf(flags=0x41A, result=3)
        self.finish("Connection timeout", mode="staying in schedule", state="41a")
        self.check()
        self.resume.assert_not_called()
        self.finish("Connection timeout", state="41a", age=10)
        self.check()
        self.resume.assert_not_called()
        self.now += 30
        self.check()
        self.resume.assert_called_once()

    def test_network_failure_cannot_override_a_paused_or_conflicting_manifest(self):
        self.finish("No connection", state="41a")
        for flags, result in ((0x612, 39), (0x612, 3), (0x61A, 3), (0x41A, 39)):
            with self.subTest(flags=flags, result=result):
                self.acf(flags=flags, result=result)
                self.check()
                self.resume.assert_not_called()

    def test_delayed_network_retry_after_queue_bit_clears(self):
        self.line("state changed : Update Required,Update Started, (Update delayed for 30 secs)")
        self.finish("No connection", state="41a")
        self.acf(flags=0x612, result=3)
        self.check()
        self.resume.assert_not_called()
        self.acf(flags=0x412, result=3)
        self.check()
        self.resume.assert_called_once()

    def test_busy_manifest_protects_other_game_after_log_rotation(self):
        self.acf(202, library=0, flags=0x100502, result=0)
        self.finish()
        self.check()
        self.resume.assert_not_called()

    def test_other_game_starts_during_recheck_without_log_entry(self):
        self.finish()
        scan = w.games
        first = scan(self.root)
        self.acf(202, library=0, flags=0x100502, result=0)
        self.mock(w, "games", side_effect=[first, scan(self.root)])
        self.check()
        self.resume.assert_not_called()

    def test_plain_queue_has_no_retry_even_if_the_game_is_partial(self):
        self.acf(flags=0x41A, result=0)
        self.line("state changed : Update Required,Update Queued,Update Started,")
        self.line("Current download rate: 0.000 Mbps", app=None, age=0)
        self.check()
        self.now += 3600
        self.check()
        self.resume.assert_not_called()

    def test_session_restart_and_older_events_are_ignored(self):
        self.finish(age=8000)
        self.check()
        self.assertNotIn(101, self.watch.history.latest)
        self.finish(age=4000)
        self.check()
        self.resume.assert_not_called()
        self.finish(age=200)
        self.check(live=False)
        self.get_client.return_value = replace(self.client, pid=99, started=self.now - 10)
        self.check()
        self.assertNotIn(101, self.watch.history.latest)
        self.resume.assert_not_called()

    def test_absent_steam_gaming_and_dry_run_never_dispatch(self):
        self.finish()
        self.get_client.return_value = None
        self.check()
        self.get_client.return_value = replace(self.client, gaming=True)
        self.check()
        self.get_client.return_value = self.client
        self.check(live=False)
        self.check(enabled=lambda: False)
        self.resume.assert_not_called()
        self.assertEqual(self.watch.total, 0)

    def test_manifest_guards_scheduled_running_completed_and_invalid(self):
        self.finish()
        for change in (
            {"scheduled": self.now + 60},
            {"flags": 0x612 | 0x100},
            {"flags": 0x612 | 0x100000},
            {"flags": 0x612 | 0x200000},
            {"flags": 0x612 | 0x400000},
            {"flags": 0x612 | 0x800000},
            {"flags": 0x4},
            {"flags": 0x402},
            {"result": 0},
            {"done": 500, "total": 500},
            {"done": 600, "total": 500},
            {"done": 0, "total": 0},
            {"done": -1},
        ):
            with self.subTest(change=change):
                self.acf(**change)
                self.check()
                self.resume.assert_not_called()

    def test_repeat_requests_back_off_without_progress(self):
        self.finish()
        self.check()
        self.check()
        self.now += 29
        self.check()
        self.assertEqual(self.resume.call_count, 1)
        self.now += 1
        self.check()
        self.assertEqual(self.resume.call_count, 2)
        self.now += 30
        self.check()
        self.assertEqual(self.resume.call_count, 2)
        self.now += 30
        self.check()
        self.assertEqual(self.resume.call_count, 3)
        self.assertEqual(self.watch.total, 3)

    def test_a_later_failure_after_real_progress_resets_backoff(self):
        self.finish()
        self.check()
        self.now += 30
        self.check()
        self.assertEqual(self.watch.retries[101].failures, 2)
        self.now += 30
        self.acf(done=3000000000)
        self.finish(age=5)
        self.check()
        self.assertEqual(self.resume.call_count, 3)
        self.assertEqual(self.watch.retries[101].failures, 1)

    def test_only_one_request_per_check_for_simultaneous_failures(self):
        self.acf(202, library=0)
        self.finish(app=202, age=120)
        self.finish(app=101, age=60)
        self.check()
        self.resume.assert_called_once()
        self.assertEqual(self.resume.call_args.args[1].app, 101)

    def test_steam_confirmation_then_completion_clears_retry(self):
        self.finish()
        self.check()
        self.now += 30
        self.line("App update changed : Running Update,Downloading,Staging,", age=20)
        self.acf(done=2600000000, flags=0x100502, result=0)
        self.check()
        self.assertTrue(self.watch.retries[101].confirmed)
        self.finish("No Error", state="c", age=0)
        self.acf(flags=0x4, result=0, done=0, total=0)
        self.now += 300
        self.check()
        self.assertNotIn(101, self.watch.retries)
        self.resume.assert_called_once()

    def test_incomplete_log_line_and_log_replacement(self):
        self.finish(end=False)
        self.check()
        self.resume.assert_not_called()
        with self.log.open("ab") as out:
            out.write(b"\r\n")
        self.check(live=False)
        self.assertEqual(self.watch.history.latest[101].kind, "failed")
        self.log.write_bytes(b"unrelated rotated log\r\n" * 20)
        self.check()
        self.assertNotIn(101, self.watch.history.latest)
        self.resume.assert_not_called()

    def test_pause_during_pre_dispatch_recheck(self):
        self.finish()
        read = self.watch.history.read
        calls = 0

        def read_and_pause(client):
            nonlocal calls
            calls += 1
            if calls == 2:
                self.finish("Suspended", age=0)
            return read(client)

        self.mock(self.watch.history, "read", side_effect=read_and_pause)
        self.check()
        self.assertEqual(calls, 2)
        self.resume.assert_not_called()

    def test_manifest_changed_during_pre_dispatch_recheck(self):
        self.finish()
        games = w.games
        scans = 0

        def scan(root):
            nonlocal scans
            scans += 1
            if scans == 2:
                self.acf(flags=0x4, result=0, done=0, total=0)
            return games(root)

        self.mock(w, "games", side_effect=scan)
        self.check()
        self.assertEqual(scans, 2)
        self.resume.assert_not_called()

    def test_progress_and_aggregate_speed_have_freshness_guards(self):
        self.acf(flags=0x402, result=0, done=5_000_000, total=20_000_000)
        self.line("App update changed : Running Update,Downloading,Staging,", age=15)
        self.line("Current download rate: 8.000 Mbps", app=None, age=2)
        report = self.check()
        self.assertEqual((report.progress, report.speed_mbps, report.eta_seconds), (0.25, 8, 15))
        self.now += 100
        self.assertIsNone(self.check().speed_mbps)
        self.line("Current download rate: 0.000 Mbps", app=None, age=0)
        self.assertIsNone(self.check().eta_seconds)
        self.acf(202, flags=0x402, result=0)
        self.line("App update changed : Running Update,Downloading,Staging,", app=202, age=0)
        self.line("Current download rate: 10 Mbps", app=None, age=0)
        self.assertIsNone(self.check().eta_seconds)
        self.resume.assert_not_called()

    def test_diagnosis_for_nonrecoverable_errors_avoids_untrusted_strings(self):
        for problem, word in [
            ("Disk write failure", "写入权限"),
            ("Missing file privileges", "权限"),
            ("Not enough disk space", "解压"),
        ]:
            self.finish(problem)
            self.assertIn(word, self.check().diagnosis)
        self.finish("unknown https://example.invalid/token")
        self.assertNotIn("token", self.check().info)
        self.resume.assert_not_called()

    def test_no_progress_stops_retry_and_releases_power(self):
        self.finish()
        for _ in range(w.NO_PROGRESS_LIMIT):
            self.assertEqual(self.check().state, "已请求续传")
            self.now += 600
        status = self.check()
        self.assertEqual(status.state, "重试已暂停")
        self.assertFalse(status.keep_awake)
        self.assertEqual(status.confirmed, 0)
        self.assertEqual(self.resume.call_count, w.NO_PROGRESS_LIMIT)
        self.now += 600
        self.finish(age=0)
        self.acf(done=3_000_000_000)
        status = self.check()
        self.assertEqual(status.state, "已请求续传")
        self.assertEqual(status.confirmed, 1)
        self.assertEqual(self.check().confirmed, 1)

    def test_monitor_only_and_dry_run_do_not_request_retry(self):
        self.finish()
        self.assertEqual(self.check(auto_resume=False).state, "等待确认")
        self.assertEqual(self.check(live=False).state, "可以重试")
        self.assertFalse(self.check(auto_resume=False).keep_awake)
        self.resume.assert_not_called()

    def test_space_error_before_download_starts_provides_advice(self):
        self.acf(flags=2, done=0, total=0)
        self.finish("Not enough disk space", state="2")
        report = self.check()
        self.assertIn("解压", report.diagnosis)
        self.assertIsNone(report.progress)
        self.assertFalse(report.keep_awake)
        self.resume.assert_not_called()


if __name__ == "__main__":
    unittest.main()
