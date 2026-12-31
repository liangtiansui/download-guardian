"""Bilingual UI tests. No live Steam client, startup writes or real user settings."""

from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from display import activity_text
from test_guardian import app


class ActivityLanguageTests(unittest.TestCase):
    def test_events_keep_game_titles_and_do_not_change_raw_text(self):
        name = "示范 · Demo"
        for event, expected in (
            ("正在下载", "Downloading"),
            ("Steam 已确认完成", "Steam confirmed completion"),
            ("下载已完成", "Download complete"),
            (
                "网络连接中断，已请求续传（1,024 字节，库 3）",
                "Connection lost · retry requested · 1,024 bytes, library 3",
            ),
        ):
            line = f"{name} · {event}"
            self.assertEqual(activity_text(line, True), f"{name} · {expected}")
            self.assertEqual(activity_text(line, False), line)
        self.assertEqual(activity_text("Unknown custom event", True), "Unknown custom event")

    def test_power_and_lock_details(self):
        self.assertEqual(activity_text("暂停监测", True), "Monitoring paused")
        self.assertIn("normal sleep", activity_text("已解除防休眠，恢复系统原有睡眠策略", True))
        line = "App 20 · 占用复查 08:03:15.337 · Editor.exe (PID 12) · 存在共享冲突"
        self.assertEqual(activity_text(line, True), "App 20 · Sharing conflict · Editor.exe (PID 12)")


class LanguageSwitchTests(unittest.TestCase):
    def setUp(self):
        self.panel = app.Panel(app.tk.Tk(), [], testing=True)
        self.addCleanup(self.panel.quit)

    def test_switch_round_trip_keeps_active_work_and_timers(self):
        p = self.panel
        p.busy = True
        p.opts.auto_resume = True
        p.sync()
        p.finish.arm("sleep")
        p.next_check = 60
        before = replace(p.opts)
        epoch = p.epoch
        for english, target in [(True, "中文"), (False, "English")]:
            p.language.invoke()
            self.assertEqual(p.opts, replace(before, english=english))
            self.assertEqual(p.language["text"], target)
            self.assertEqual(p.tray.english, english)
            self.assertEqual(p.epoch, epoch)
            self.assertTrue(p.enabled.is_set() and p.retry.is_set() and p.busy)
            self.assertEqual(p.next_check, 60)
            self.assertEqual(p.finish.action, "sleep")

    def test_countdown_blocks_switch(self):
        p = self.panel
        p.finish.arm("shutdown")
        p.finish.deadline = app.time.monotonic() + 55
        p.refresh()
        self.assertEqual(str(p.language["state"]), "disabled")
        p.toggle_language()
        self.assertFalse(p.opts.english)
        self.assertEqual(p.finish.action, "shutdown")
        self.assertIsNotNone(p.finish.deadline)
        p.cancel_action()
        self.assertEqual(str(p.language["state"]), "normal")

    def test_language_persists_without_startup_read_or_write(self):
        p = self.panel
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "settings.json"
            save = app.Options.save
            with (
                patch.object(app.Options, "save", lambda opts: save(opts, path)),
                patch.object(app, "startup_value") as read,
                patch.object(app, "set_startup") as write,
                patch.object(p, "activity"),
                patch.object(p, "testing", False),
            ):
                p.toggle_language()
                self.assertTrue(app.Options.read(path).english)
                p.toggle_language()
                self.assertFalse(app.Options.read(path).english)
            read.assert_not_called()
            write.assert_not_called()

    def test_storage_error_keeps_language(self):
        p = self.panel
        with (
            patch.object(p, "testing", False),
            patch.object(app.Options, "save", side_effect=OSError("test")),
            patch.object(app.messagebox, "showerror") as error,
        ):
            p.toggle_language()
            error.assert_called_once()
            self.assertFalse(p.opts.english or p.tray.english)

    def test_header_fits_both_languages_and_legacy_notice(self):
        p = self.panel
        p.visible_icon = p.legacy = True
        for scale in (1, 1.25, 1.5, 2):
            p.scale = scale
            for english in (True, False):
                p.opts.english = english
                p.build()
                p.refresh()
                p.root.update_idletasks()
                self.assertLessEqual(
                    p.language.master.winfo_reqwidth() + p.px(24) * 2, p.root.winfo_reqwidth()
                )
                self.assertLessEqual(
                    p.footer.master.winfo_reqwidth() + p.px(20) * 2, p.root.winfo_reqwidth()
                )
