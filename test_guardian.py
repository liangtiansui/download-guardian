"""Integration and preference checks. No real registry writes, retry or power actions."""

from dataclasses import replace
from importlib.machinery import SourceFileLoader
from importlib.util import module_from_spec, spec_from_loader
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch
import queue
import threading

import guardian as g
import queue_session
import watcher as w
import test_watcher
from display import describe, progress_text

loader = SourceFileLoader("app_under_test", str(Path(__file__).with_name("steam_guard.pyw")))
app = module_from_spec(spec_from_loader(loader.name, loader))
loader.exec_module(app)


class SettingsTests(unittest.TestCase):
    def test_defaults_are_local_and_non_intervening(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "nested" / "settings.json"
            options = g.Options.read(path)
            self.assertFalse(options.auto_resume)
            self.assertFalse(options.on_battery)
            self.assertTrue(options.notify and options.prevent_sleep)
            self.assertFalse(options.paused)
            options.english = True
            options.save(path)
            self.assertEqual(options, g.Options.read(path))
            self.assertNotIn("shutdown", path.read_text())
            self.assertFalse(path.with_suffix(".tmp").exists())

    def test_untrusted_settings_cannot_enable_retry(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "settings.json"
            for data in ("[]", "{", '{"auto_resume":1,"on_battery":"false","action":"shutdown"}'):
                path.write_text(data)
                self.assertEqual(g.Options.read(path), g.Options())

    def test_power_policy(self):
        opts = g.Options()
        self.assertTrue(g.power_allowed(opts, None))
        self.assertFalse(g.power_allowed(opts, 95))
        opts.on_battery = True
        for percent in (-1, 0, 20):
            self.assertFalse(g.power_allowed(opts, percent))
        self.assertTrue(g.power_allowed(opts, 21))
        self.assertFalse(g.power_allowed(replace(opts, paused=True), None))
        self.assertFalse(g.power_allowed(replace(opts, prevent_sleep=False), None))

    def test_power_release_failure_is_retried_even_when_paused(self):
        with patch.object(queue_session, "execution", side_effect=[1, 1, 0, 1]):
            awake = queue_session.Awake()
            awake.set(True, 10)
            with self.assertLogs("steam_watcher", level="ERROR"):
                awake.set(False, 20)
            self.assertTrue(awake.on and awake.error)
            with patch.object(queue_session.time, "monotonic", return_value=24):
                self.assertTrue(awake.expire())
            self.assertFalse(awake.on or awake.error)

    def test_startup_refuses_to_overwrite_a_different_installation(self):
        with (
            patch.object(g, "startup_value", return_value="elsewhere.exe"),
            patch.object(g.winreg, "CreateKeyEx") as key,
        ):
            for enabled in (True, False):
                with self.assertRaises(OSError):
                    g.set_startup(enabled)
            key.assert_not_called()

    def test_frozen_startup_path_with_spaces(self):
        with (
            patch.object(g.sys, "frozen", True, create=True),
            patch.object(g.sys, "executable", r"C:\My Tools\DownloadGuardian.exe"),
        ):
            self.assertEqual(g.startup_command(), r'"C:\My Tools\DownloadGuardian.exe" --background')

    def test_alerts_throttle_issues_but_allow_recovery(self):
        alerts = g.Notifications()
        issue = w.Report("等待确认", "test")
        self.assertEqual(alerts.consume(issue, 10), [("problem", "Steam")])
        self.assertFalse(alerts.consume(issue, 250))
        self.assertTrue(alerts.consume(issue, 610))
        done = w.Report("等待下载", "", confirmed=1, completed=("Example",))
        self.assertEqual(alerts.consume(done, 611), [("completed", "Example"), ("recovered", "1")])
        self.assertFalse(alerts.consume(replace(done, completed=()), 650))

    def test_progress_never_rounds_up_prematurely(self):
        game = w.Game(1, "Demo", 0, Path(), 0, 0, 99999, 100000, 0)
        self.assertEqual(progress_text(game, False)[0], "99.9%")
        self.assertEqual(progress_text(replace(game, total=0), True)[0], "—")
        self.assertEqual(g.duration(3700), "1 h 02 min")
        self.assertEqual(g.duration(None), "—")
        self.assertIn("space", describe(w.Report("需要查看 Steam", "磁盘空间不足"), True)[2])


class FinishTests(unittest.TestCase):
    def setUp(self):
        self.client = w.Client(Path("steam.exe"), 7, 100)
        game = w.Game(101, "Sample", 0, Path(), 0, 0, 5, 10, 0)
        self.started = w.Report("正在下载", "", game, keep_awake=True)
        self.done = w.Report("等待下载", "", completed=("Sample",), queue_clear=True, idle_verified=True)
        self.idle = w.Report("等待下载", "", idle_verified=True)
        self.finish = g.Finish()

    def countdown(self, action="sleep"):
        self.finish.arm(action)
        self.assertIsNone(self.finish.check(self.started, self.client, 10))
        self.assertEqual(self.finish.check(self.done, self.client, 20), "countdown")
        self.assertEqual(self.finish.deadline, 80)

    def test_default_and_old_downloads_do_nothing(self):
        for r in (self.started, self.done, self.idle):
            self.assertIsNone(self.finish.check(r, self.client, 10))
        self.finish.arm("shutdown")
        self.assertIsNone(self.finish.check(self.done, self.client, 20))
        self.assertIsNone(self.finish.deadline)

    def test_only_after_sixty_seconds_and_once(self):
        for action in ("shutdown", "sleep"):
            self.countdown(action)
            self.assertIsNone(self.finish.check(self.idle, self.client, 79.999))
            self.assertEqual(self.finish.check(self.idle, self.client, 80), action)
            self.assertIsNone(self.finish.check(self.idle, self.client, 81))
            self.assertEqual(self.finish.action, "none")

    def test_cancel_if_game_launches_steam_restarts_or_status_is_unknown(self):
        for r, client, at in (
            (self.idle, None, 80),
            (self.idle, replace(self.client, gaming=True), 80),
            (self.idle, replace(self.client, started=200), 80),
            (self.idle, self.client, 96),
            (self.started, self.client, 60),
            (replace(self.idle, keep_awake=None), self.client, 80),
            (replace(self.idle, idle_verified=False), self.client, 80),
        ):
            self.countdown()
            self.assertEqual(self.finish.check(r, client, at), "cancelled")
            self.assertEqual(self.finish.action, "none")

    def test_manual_cancellation_invalidates_final_observation(self):
        self.countdown()
        self.finish.cancel()
        self.assertIsNone(self.finish.check(self.idle, self.client, 80))

    def test_incomplete_or_paused_queue_never_counts_down(self):
        self.finish.arm("sleep")
        self.finish.check(self.started, self.client, 10)
        self.assertEqual(
            self.finish.check(replace(self.done, queue_clear=False), self.client, 20), "cancelled"
        )
        self.assertIsNone(self.finish.deadline)

    def test_only_fast_fresh_visible_final_check_can_act(self):
        for read_only, start, delivered, visible, modal, expected in (
            (True, 80, 81, "normal", None, True),
            (True, 79, 81, "normal", None, False),
            (True, 80, 89, "normal", None, False),
            (False, 80, 81, "normal", None, False),
            (True, 80, 81, "iconic", None, False),
            (True, 80, 81, "normal", object(), False),
        ):
            self.countdown()
            panel = Mock(epoch=1, finish=self.finish, testing=False, opts=g.Options())
            panel.watch.client = self.client
            panel.root.state.return_value = visible
            panel.root.grab_current.return_value = modal
            panel.alerts.consume.return_value = []
            with (
                patch.object(app, "battery", return_value=None),
                patch.object(app.time, "monotonic", return_value=delivered),
                patch.object(app, "finish_action") as action,
            ):
                app.Panel.process(panel, (1, self.idle, delivered, read_only, start))
                self.assertEqual(action.called, expected)


class MonitorIntegration(unittest.TestCase):
    setUp = test_watcher.WatcherTests.setUp
    tearDown = test_watcher.WatcherTests.tearDown
    mock = test_watcher.WatcherTests.mock
    acf = test_watcher.WatcherTests.acf
    line = test_watcher.WatcherTests.line
    finish = test_watcher.WatcherTests.finish

    def panel(self, legacy, retry):
        panel = app.Panel.__new__(app.Panel)
        panel.watch, panel.check, panel.tray = self.watch, Mock(), Mock()
        panel.testing = panel.busy = panel.quitting = False
        panel.enabled, panel.retry = threading.Event(), threading.Event()
        panel.legacy, panel.level, panel.epoch = legacy, None, 0
        panel.opts, panel.finish, panel.inbox = (
            g.Options(auto_resume=retry),
            g.Finish(),
            queue.SimpleQueue(),
        )
        panel.sync()
        return panel

    def poll(self, panel):
        with patch.object(app, "legacy_running", return_value=panel.legacy):
            panel.inspect()
            _, report, _, _, _ = panel.inbox.get(timeout=4)
        panel.busy = False
        return report

    def test_monitor_only_and_legacy_still_report_completion(self):
        for legacy in [False, True]:
            self.now += 30
            panel = self.panel(legacy, legacy)
            self.acf(flags=0x402, result=0, done=1)
            self.line("App update changed : Running Update,Downloading,Staging,", age=0)
            self.assertTrue(self.poll(panel).keep_awake)
            self.now += 30
            self.finish("No Error", state="c", age=0)
            self.acf(flags=4, result=0, done=0, total=0)
            self.assertEqual(len(self.poll(panel).completed), 1)
        self.resume.assert_not_called()

    def test_retries_require_explicit_opt_in_and_no_legacy_instance(self):
        self.finish()
        self.assertEqual(self.watch.check().state, "等待确认")
        for legacy, retry in [(True, True), (False, False)]:
            self.assertEqual(self.poll(self.panel(legacy, retry)).state, "等待确认")
        self.resume.assert_not_called()
        self.assertEqual(self.poll(self.panel(False, True)).state, "已请求续传")
        self.resume.assert_called_once()


if __name__ == "__main__":
    unittest.main()
