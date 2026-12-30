"""Windows idle-sleep protection for arbitrary Steam queues, on the main UI thread."""

import ctypes as c
import time

from watcher import logger

CONTINUOUS, SYSTEM_REQUIRED = 0x80000000, 1
execution = c.WinDLL("kernel32", use_last_error=True).SetThreadExecutionState
execution.argtypes = [c.c_uint32]
execution.restype = c.c_uint32


class Awake:
    """The UI thread owns the request. Never change the user's power plan."""

    def __init__(self):
        self.on = False
        self.error = False
        self.last_active = None
        self.retry_release = 0

    def set(self, wanted, now=None):
        now = time.monotonic() if now is None else now
        if wanted is None:
            # Brief read errors should not interrupt a multi-hour transfer.
            # A persistent fault must not keep the computer awake indefinitely.
            wanted = self.on and self.last_active is not None and now - self.last_active < 120
        elif wanted:
            self.retry_release = 0
            self.last_active = now
        else:
            self.last_active = None
        if not wanted and not self.on:
            self.error = False
            return
        flags = CONTINUOUS | (SYSTEM_REQUIRED if wanted else 0)
        previous = execution(flags)
        if not previous:
            if not self.error:
                logger.error("更改防休眠状态失败，Windows 错误 %s", c.get_last_error())
            self.error = True
            if not wanted:
                self.retry_release = now + 3
            return
        self.retry_release = 0
        self.error = False
        if wanted != self.on:
            self.on = wanted
            if wanted:
                confirmed = execution(flags)
                logger.info("自动防休眠已生效 · Windows 线程状态 0x%08X", confirmed)
            else:
                logger.info("已解除防休眠，恢复系统原有睡眠策略")

    def expire(self):
        # Called by Tk even when a file system read on a worker stalls.
        now = time.monotonic()
        if self.on and (
            now >= self.retry_release
            if self.retry_release
            else self.last_active is not None and now - self.last_active >= 120
        ):
            self.set(False, now)
            return True
        return False
