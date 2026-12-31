"""Per-user preferences, alert policy and reversible Windows integration."""

from __future__ import annotations

import ctypes as c
import json
import os
import subprocess
import sys
import winreg
from dataclasses import asdict, dataclass, fields
from pathlib import Path

VERSION = "0.1.2"
NAME = "Download Guardian"
DATA = Path(os.environ["LOCALAPPDATA"]) / "DownloadGuardian"
PREFS = DATA / "settings.json"
LOGFILE = DATA / "guardian.log"
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"


@dataclass
class Options:
    notify: bool = True
    prevent_sleep: bool = True
    on_battery: bool = False
    auto_resume: bool = False
    paused: bool = False
    english: bool = False

    @classmethod
    def read(cls, path=PREFS):
        try:
            values = json.loads(path.read_text("utf-8"))
            if isinstance(values, dict):
                return cls(
                    **{f.name: values[f.name] for f in fields(cls) if type(values.get(f.name)) is bool}
                )
        except (OSError, ValueError):
            pass
        return cls()

    def save(self, path=PREFS):
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(asdict(self), indent=2), "utf-8")
        os.replace(tmp, path)


def startup_command():
    exe = Path(sys.executable)
    # Installed editions must pass the same signed inventory check at login.
    app = Path(__file__).resolve().parent
    if app.name.lower() == "app" and not getattr(sys, "frozen", False):
        shell = Path(os.environ["SystemRoot"]) / "System32" / "cmd.exe"
        launcher = app.parent / "Start.cmd"
        return f'"{shell}" /d /s /c ""{launcher}" --background"'
    args = [str(exe)]
    if not getattr(sys, "frozen", False):
        args = [str(exe.with_name("pythonw.exe")), str(Path(__file__).with_name("steam_guard.pyw"))]
    return subprocess.list2cmdline(args + ["--background"])


def startup_value():
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
            return winreg.QueryValueEx(key, "DownloadGuardian")[0]
    except FileNotFoundError:
        return None


def set_startup(on):
    before = startup_value()
    cmd = startup_command()
    if before is not None and before != cmd:
        raise OSError("Another installation owns this startup entry.")
    with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, RUN_KEY, access=winreg.KEY_SET_VALUE) as key:
        if on:
            winreg.SetValueEx(key, "DownloadGuardian", 0, winreg.REG_SZ, cmd)
        elif before is not None:
            winreg.DeleteValue(key, "DownloadGuardian")


class PowerStatus(c.Structure):
    _fields_ = [
        ("ac", c.c_ubyte),
        ("flags", c.c_ubyte),
        ("percent", c.c_ubyte),
        ("reserved", c.c_ubyte),
        ("remaining", c.c_uint32),
        ("full", c.c_uint32),
    ]


def battery():
    p = PowerStatus()
    if not c.windll.kernel32.GetSystemPowerStatus(c.byref(p)):
        return -1
    if p.ac == 1 or p.flags == 128:
        return None
    if p.ac != 0:
        return -1
    return p.percent if p.percent <= 100 else -1


def power_allowed(options, percent):
    if options.paused or not options.prevent_sleep:
        return False
    return percent is None or (options.on_battery and percent > 20)


def duration(seconds):
    if seconds is None or seconds <= 0:
        return "—"
    if seconds < 60:
        return "< 1 min"
    minutes = (seconds + 59) // 60
    if minutes >= 60:
        return f"{minutes // 60} h {minutes % 60:02d} min"
    return f"{minutes} min"


class Notifications:
    """Treat an incident as a single notification even during backoff."""

    def __init__(self):
        self.last = {}
        self.confirmed = 0

    def consume(self, report, now):
        events = []
        for name in report.completed:
            events.append(("completed", name))
        if report.confirmed > self.confirmed:
            events.append(("recovered", str(report.confirmed)))
        self.confirmed = report.confirmed
        if report.state in {"等待确认", "重试已暂停", "需要查看 Steam", "检查失败", "等待文件释放"}:
            key = (report.game.app if report.game else None, report.state)
            if now >= self.last.get(key, -600) + 600:
                events.append(("problem", report.game.name if report.game else "Steam"))
                self.last[key] = now
        return events


class Finish:
    """One-shot only. Idle, speed zero and stale success records never arm a timer."""

    def __init__(self):
        self.cancel()

    def cancel(self):
        self.action = "none"
        self.deadline = None
        self.session = None
        self.observed = False

    def arm(self, action):
        self.cancel()
        if action not in {"sleep", "shutdown", "none"}:
            raise ValueError(action)
        self.action = action

    def check(self, report, client, now):
        if self.action == "none":
            return None
        if not client or client.gaming or report.keep_awake is None:
            self.cancel()
            return "cancelled"
        session = (client.pid, client.started)
        if self.session and self.session != session:
            self.cancel()
            return "cancelled"
        self.session = session
        if self.deadline is not None:
            if not report.idle_verified or now > self.deadline + 15:
                self.cancel()
                return "cancelled"
            if now >= self.deadline:
                action = self.action
                self.cancel()
                return action
        elif self.observed and report.queue_clear and report.completed and report.idle_verified:
            self.deadline = now + 60
            return "countdown"
        elif report.state in {"正在下载", "Steam 正在处理"} and report.game:
            self.observed = True
        elif self.observed and not report.keep_awake:
            self.cancel()
            return "cancelled"
        return None


def finish_action(action):
    if action == "sleep":
        if not c.windll.powrprof.SetSuspendState(False, False, False):
            raise OSError("Windows declined sleep")
    elif action == "shutdown":
        # No /f or delayed forced shutdown. Apps may veto to preserve unsaved work.
        subprocess.run(
            [str(Path(os.environ["SystemRoot"]) / "System32" / "shutdown.exe"), "/s", "/t", "0"],
            check=True,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
    else:
        raise ValueError(action)
