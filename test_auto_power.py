"""Power decisions from synthetic Steam sessions. No Windows power requests or real Steam."""

from dataclasses import replace
import unittest

import test_watcher


class AutomaticPowerTests(unittest.TestCase):
    # Reuse the fake VDF/ACF files, clock and process mocks, not the other tests.
    setUp = test_watcher.WatcherTests.setUp
    tearDown = test_watcher.WatcherTests.tearDown
    mock = test_watcher.WatcherTests.mock
    acf = test_watcher.WatcherTests.acf
    line = test_watcher.WatcherTests.line
    finish = test_watcher.WatcherTests.finish
    check = test_watcher.WatcherTests.check

    def assert_power(self, expected):
        report = self.check()
        self.assertIs(report.keep_awake, expected, report)
        return report

    def start(self, app, library=1):
        # Steam may keep the saved byte count and busy flags at zero while downloading.
        self.acf(app, library, flags=0x402, result=0, done=0)
        self.line("App update changed : Running Update,Downloading,Staging,", app, age=0)

    def complete(self, app, library=1):
        self.finish("No Error", app, state="c", age=0)
        self.acf(app, library, flags=4, result=0, done=0, total=0)

    def test_any_game_can_start_again_after_queue_finishes(self):
        self.assert_power(False)
        for app, volume in [(7777777, 0), (8123456, 1), (7777777, 0)]:
            with self.subTest(app=app, volume=volume):
                self.now += 300
                self.start(app, volume)
                report = self.assert_power(True)
                self.assertEqual((report.game.app, report.game.volume), (app, volume))
                self.now += 300
                self.complete(app, volume)
                self.assert_power(False)
        self.resume.assert_not_called()

    def test_back_to_back_cross_library_downloads_do_not_release_early(self):
        self.start(101)
        self.assert_power(True)
        self.now += 30
        self.complete(101)
        self.start(202, 0)
        self.assertEqual(self.assert_power(True).game.app, 202)
        self.now += 30
        self.complete(202, 0)
        self.assert_power(False)
        self.resume.assert_not_called()

    def test_paused_or_failed_other_game_does_not_cancel_active_download(self):
        self.start(988877, 0)
        self.finish("Suspended", 101, mode="staying in schedule", state="41a", age=0)
        self.assert_power(True)
        self.finish("Not enough disk space", 101, age=0)
        self.assert_power(True)
        self.complete(988877, 0)
        self.assert_power(False)
        self.resume.assert_not_called()

    def test_zero_rate_and_install_phases_stay_awake_until_done(self):
        self.acf(flags=0x402, result=0)
        for phase in (
            "Reconfiguring",
            "Preallocating",
            "Downloading,Staging",
            "Staging",
            "Validating",
            "Verifying Staged",
            "Committing",
        ):
            with self.subTest(phase=phase):
                self.now += 30
                self.line(f"App update changed : Running Update,{phase},", age=0)
                self.line("Current download rate: 0.000 Mbps", app=None, age=0)
                self.assert_power(True)
        self.complete(101)
        self.line("Current download rate: 16.250 Mbps", app=None, age=0)
        self.assert_power(False)
        self.resume.assert_not_called()

    def test_busy_manifest_without_log_then_install_complete(self):
        self.acf(flags=0x100502, result=0)
        self.assert_power(True)
        self.acf(flags=4, result=0, done=0, total=0)
        self.assert_power(False)
        self.resume.assert_not_called()

    def test_manual_pause_stops_power_then_restart_reacquires(self):
        self.start(101)
        self.assert_power(True)
        self.now += 30
        self.line("update canceled : Disabled (Suspended)", age=0)
        self.finish("Suspended", mode="staying in schedule", state="41a", age=0)
        self.acf(flags=0x402, result=4)
        self.assert_power(False)
        self.now += 30
        self.start(101)
        self.assert_power(True)
        self.resume.assert_not_called()

    def test_network_delay_and_retry_backoff_both_keep_power(self):
        self.acf(flags=0x41A, result=3)
        self.line("state changed : Update Required,Update Started, (Update delayed for 300 secs)", age=0)
        self.finish("No connection", state="41a", age=0)
        self.assert_power(True)
        self.now += 299
        self.assert_power(True)
        self.resume.assert_not_called()
        self.now += 1
        self.assert_power(True)
        self.resume.assert_called_once()
        self.now += 5
        self.assert_power(True)
        self.resume.assert_called_once()
        self.complete(101)
        self.assert_power(False)

    def test_lock_retry_stays_awake_but_manual_cancellation_wins(self):
        self.finish()
        self.assert_power(True)
        self.resume.assert_called_once()
        self.finish("Canceled", age=0)
        self.assert_power(False)
        self.resume.assert_called_once()

    def test_scheduled_and_unrecoverable_downloads_allow_sleep(self):
        self.acf(flags=0x41A, result=0, scheduled=self.now + 86400)
        self.line("state changed : Update Required,Update Queued,Update Started,")
        self.assert_power(False)
        self.acf()
        for reason in (
            "Disk write failure",
            "Missing file privileges",
            "Corrupt disk",
            "Not enough disk space",
            "Unknown failure",
        ):
            with self.subTest(reason=reason):
                self.finish(reason, age=0)
                self.assert_power(False)
        self.resume.assert_not_called()

    def test_steam_exit_and_restart_ignore_old_activity(self):
        self.start(101)
        self.assert_power(True)
        self.get_client.return_value = None
        self.assert_power(False)
        self.now += 90
        self.get_client.return_value = replace(self.client, pid=222, started=self.now)
        self.assert_power(False)
        self.start(101)
        self.assert_power(True)
        self.resume.assert_not_called()

    def test_completion_is_one_shot_but_idle_can_be_rechecked(self):
        self.start(101)
        self.assertFalse(self.check().idle_verified)
        self.now += 30
        self.complete(101)
        status = self.check()
        self.assertEqual(status.completed, ("模拟游戏 101",))
        self.assertTrue(status.queue_clear)
        self.assertTrue(status.idle_verified)
        repeated = self.check(live=False)
        self.assertTrue(repeated.idle_verified)
        self.assertFalse(repeated.queue_clear)
        self.assertFalse(repeated.completed)
        self.updating.return_value = True
        self.assertFalse(self.check(live=False).idle_verified)
        self.updating.return_value = False
        self.get_client.return_value = replace(self.client, gaming=True)
        self.assertFalse(self.check(live=False).idle_verified)

    def test_historical_success_and_activity_without_final_result_never_notify(self):
        self.complete(101)
        self.assertFalse(self.check().completed)
        self.start(101)
        self.check(live=False)
        self.complete(101)
        self.assertFalse(self.check().completed)
        self.now += 30
        self.start(101)
        self.check()
        self.now += 30
        self.line("state changed : Fully Installed,", age=0)
        self.acf(flags=4, result=0, done=0, total=0)
        self.assertFalse(self.check().queue_clear)
        self.assertFalse(self.check().completed)

    def test_completing_one_game_never_acts_on_a_busy_or_incomplete_queue(self):
        for flags in (0x612, 0x41A, 0x402, 0x100502, 6):
            with self.subTest(flags=flags):
                self.now += 30
                self.start(101)
                self.acf(202, flags=flags)
                self.check()
                self.now += 30
                self.complete(101)
                status = self.check()
                self.assertTrue(status.completed)
                self.assertFalse(status.idle_verified)
                self.assertFalse(status.queue_clear)
        self.resume.assert_not_called()

    def test_malformed_duplicate_and_scheduled_manifests_block_power_actions(self):
        self.complete(101)
        self.acf(202).write_text('"AppState"\n{\n"appid" "202"', encoding="utf-8")
        self.assertFalse(self.check().idle_verified)
        self.acf(202, flags=4, result=0, done=0, total=0, scheduled=self.now + 3600)
        self.assertFalse(self.check().idle_verified)
        self.acf(202, flags=4, result=0, done=0, total=0)
        self.assertTrue(self.check().idle_verified)
        self.acf(202, library=0, flags=4, result=0, done=0, total=0)
        self.assertFalse(self.check().idle_verified)

    def test_incomplete_log_and_clock_jump_do_not_authorize_automatic_action(self):
        self.start(101)
        self.check()
        self.now += 121
        self.complete(101)
        self.assertFalse(self.check().completed)
        self.line("App update changed : Running Update,", age=0, end=False)
        self.assertFalse(self.check().idle_verified)

    def test_rotating_log_cancels_armed_completion(self):
        self.start(101)
        self.check()
        self.now += 30
        self.log.write_bytes(b"new log\n")
        self.complete(101)
        self.assertFalse(self.check().queue_clear)

    def test_queue_log_blocks_idle_even_before_acf_refreshes(self):
        self.complete(101)
        self.assertTrue(self.check().idle_verified)
        self.line("state changed : Fully Installed,Update Queued,", age=0)
        self.assertFalse(self.check().idle_verified)

    def test_old_uninstall_is_not_a_pending_download_or_completion(self):
        self.complete(101)
        self.line("state changed : Uninstalled,", app=203, age=0)
        self.assertFalse(self.check().idle_verified)
        self.now += 121
        report = self.check()
        self.assertTrue(report.idle_verified)
        self.assertFalse(report.completed or report.queue_clear)
        self.line("state changed : Uninstalled,Update Queued,", app=203, age=0)
        self.assertFalse(self.check().idle_verified)

    def test_future_dated_success_never_triggers_a_power_action(self):
        self.start(101)
        self.check()
        self.acf(flags=4, result=0, done=0, total=0)
        self.finish("No Error", state="c", age=-300)
        result = self.check()
        self.assertFalse(result.completed)
        self.assertFalse(result.idle_verified)


if __name__ == "__main__":
    unittest.main()
