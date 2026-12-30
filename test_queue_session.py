"""Automatic power requests and handoffs. All Steam data is synthetic."""

from unittest.mock import patch, call
import unittest

import test_watcher
import queue_session as q
import watcher as w


class TestPowerRequest(unittest.TestCase):
    def setUp(self):
        self.exec = self.enterContext(patch.object(q, "execution", return_value=0x80000001))
        self.awake = q.Awake()

    def test_repeated_queues_allow_display_sleep_and_restore(self):
        for _ in range(2):
            self.awake.set(False)
            self.exec.assert_not_called()
            self.awake.set(True)
            self.assertTrue(self.awake.on)
            self.awake.set(False)
            self.assertFalse(self.awake.on)
            self.assertEqual(
                self.exec.call_args_list, [call(0x80000001), call(0x80000001), call(0x80000000)]
            )
            self.exec.reset_mock()

    def test_short_failures_do_not_interrupt_then_expire(self):
        self.awake.set(None, 1)
        self.assertFalse(self.awake.on)
        self.awake.set(True, 100)
        self.awake.set(None, 160)
        self.assertTrue(self.awake.on)
        self.awake.set(None, 220)
        self.assertFalse(self.awake.on)

    def test_hung_worker_releases_request(self):
        self.awake.set(True, 20)
        with patch.object(q.time, "monotonic", return_value=141):
            self.assertTrue(self.awake.expire())
            self.assertFalse(self.awake.on)

    def test_failed_request_is_not_shown_as_active(self):
        self.exec.return_value = 0
        with self.assertLogs("steam_watcher", level="ERROR"):
            self.awake.set(True)
        self.assertFalse(self.awake.on)
        self.assertTrue(self.awake.error)
        self.exec.return_value = 0x80000001
        self.awake.set(True)
        self.assertTrue(self.awake.on)
        self.assertFalse(self.awake.error)


class TestQueue(unittest.TestCase):
    setUp = test_watcher.WatcherTests.setUp
    tearDown = test_watcher.WatcherTests.tearDown
    mock = test_watcher.WatcherTests.mock
    acf = test_watcher.WatcherTests.acf
    line = test_watcher.WatcherTests.line
    finish = test_watcher.WatcherTests.finish
    check = test_watcher.WatcherTests.check

    def test_priority_handoff_is_bounded_and_respects_steam(self):
        self.acf(101, flags=0x402, result=0)
        self.acf(903, library=0, flags=0x402, result=4)
        self.line("update canceled : Priority (Suspended)", 903)
        self.finish("Suspended", app=903, mode="staying in schedule", state="40a")
        self.line("App update changed : Running Update,Downloading,Staging,", 101)
        self.assertTrue(self.check().keep_awake)
        self.now += 30
        self.finish("No Error", state="c")
        self.acf(flags=4, result=0, total=0, done=0)
        self.assertTrue(self.check().keep_awake)
        self.now += 90
        self.assertFalse(self.check().keep_awake)
        self.resume.assert_not_called()

    def test_manual_pause_precedes_priority_handoff(self):
        self.acf(101, flags=0x402, result=0)
        self.line("App update changed : Running Update,Downloading,Staging,")
        self.assertTrue(self.check().keep_awake)
        self.line("update canceled : Priority (Suspended)")
        self.line("update canceled : Disabled (Suspended)")
        self.finish("Suspended", mode="staying in schedule", state="40a")
        self.assertFalse(self.check().keep_awake)
        self.resume.assert_not_called()

    def test_log_rotation_uses_live_registry_only_for_active_partial_game(self):
        self.acf(101, flags=0x402, result=0)
        self.mock(w, "updating", return_value=True)
        self.assertTrue(self.check().keep_awake)
        self.acf(101, flags=0x402, result=4)
        self.assertFalse(self.check().keep_awake)
        self.acf(101, flags=4, result=0, total=0, done=0)
        self.assertFalse(self.check().keep_awake)
        self.resume.assert_not_called()

    def test_stale_running_event_does_not_lock_power_after_completion(self):
        self.acf(101, flags=4, result=0, total=0, done=0)
        self.line("App update changed : Running Update,Downloading,Staging,", age=300)
        self.mock(w, "updating", return_value=False)
        self.assertFalse(self.check().keep_awake)

    def test_confirmed_network_failure_with_transient_queue_bit_cleared(self):
        self.acf(101, flags=0x402, result=3)
        self.finish("No connection", state="40a")
        self.assertTrue(self.check().keep_awake)
        self.resume.assert_called_once()

    def test_suspended_manifest_overrides_network_error(self):
        self.acf(101, flags=0x402, result=4)
        self.finish("No connection", state="40a")
        self.assertFalse(self.check().keep_awake)
        self.resume.assert_not_called()


if __name__ == "__main__":
    unittest.main()
