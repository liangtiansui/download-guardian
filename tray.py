"""Small Win32 notification icon. Callbacks run on a dedicated message thread."""

import ctypes as ct
import logging
import threading
from ctypes import wintypes as wt
from pathlib import Path
from typing import Callable


_user = ct.WinDLL("user32", use_last_error=True)
_shell = ct.WinDLL("shell32", use_last_error=True)
_kernel = ct.WinDLL("kernel32", use_last_error=True)
_wndproc = ct.WINFUNCTYPE(ct.c_ssize_t, wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM)
_ICON, _UPDATE, _ALERT = 0x8001, 0x8002, 0x8003
_CLOSE, _TIMER, _CANCELMODE = 0x10, 0x113, 0x1F
_ADD, _MODIFY, _DELETE = 0, 1, 2


class _WindowClass(ct.Structure):
    _fields_ = [
        ("style", wt.UINT),
        ("proc", _wndproc),
        ("cls_extra", ct.c_int),
        ("wnd_extra", ct.c_int),
        ("instance", wt.HINSTANCE),
        ("icon", wt.HICON),
        ("cursor", wt.HANDLE),
        ("brush", wt.HBRUSH),
        ("menu", wt.LPCWSTR),
        ("name", wt.LPCWSTR),
    ]


class _IconData(ct.Structure):
    _fields_ = [
        ("size", wt.DWORD),
        ("window", wt.HWND),
        ("id", wt.UINT),
        ("flags", wt.UINT),
        ("message", wt.UINT),
        ("icon", wt.HICON),
        ("tip", wt.WCHAR * 128),
        ("state", wt.DWORD),
        ("mask", wt.DWORD),
        ("info", wt.WCHAR * 256),
        ("version", wt.UINT),
        ("title", wt.WCHAR * 64),
        ("info_flags", wt.DWORD),
        ("guid", ct.c_ubyte * 16),
        ("balloon", wt.HICON),
    ]


def _bind(dll, name, result, *args):
    proc = getattr(dll, name)
    proc.restype, proc.argtypes = result, args
    return proc


_module = _bind(_kernel, "GetModuleHandleW", wt.HMODULE, wt.LPCWSTR)
_register = _bind(_user, "RegisterClassW", wt.ATOM, ct.POINTER(_WindowClass))
_unregister = _bind(_user, "UnregisterClassW", wt.BOOL, wt.LPCWSTR, wt.HINSTANCE)
_create = _bind(
    _user,
    "CreateWindowExW",
    wt.HWND,
    wt.DWORD,
    wt.LPCWSTR,
    wt.LPCWSTR,
    wt.DWORD,
    ct.c_int,
    ct.c_int,
    ct.c_int,
    ct.c_int,
    wt.HWND,
    wt.HMENU,
    wt.HINSTANCE,
    wt.LPVOID,
)
_destroy = _bind(_user, "DestroyWindow", wt.BOOL, wt.HWND)
_default = _bind(_user, "DefWindowProcW", ct.c_ssize_t, wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM)
_post = _bind(_user, "PostMessageW", wt.BOOL, wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM)
_get = _bind(_user, "GetMessageW", ct.c_int, ct.POINTER(wt.MSG), wt.HWND, wt.UINT, wt.UINT)
_dispatch = _bind(_user, "DispatchMessageW", ct.c_ssize_t, ct.POINTER(wt.MSG))
_notify = _bind(_shell, "Shell_NotifyIconW", wt.BOOL, wt.DWORD, ct.POINTER(_IconData))
_taskbar = _bind(_user, "RegisterWindowMessageW", wt.UINT, wt.LPCWSTR)("TaskbarCreated")
_set_timer = _bind(_user, "SetTimer", ct.c_size_t, wt.HWND, ct.c_size_t, wt.UINT, wt.LPVOID)
_kill_timer = _bind(_user, "KillTimer", wt.BOOL, wt.HWND, ct.c_size_t)
_load = _bind(
    _user, "LoadImageW", wt.HANDLE, wt.HINSTANCE, wt.LPCWSTR, wt.UINT, ct.c_int, ct.c_int, wt.UINT
)
_stock = _bind(_user, "LoadIconW", wt.HICON, wt.HINSTANCE, wt.LPVOID)
_free = _bind(_user, "DestroyIcon", wt.BOOL, wt.HICON)
_menu = _bind(_user, "CreatePopupMenu", wt.HMENU)
_append = _bind(_user, "AppendMenuW", wt.BOOL, wt.HMENU, wt.UINT, ct.c_size_t, wt.LPCWSTR)
_cursor = _bind(_user, "GetCursorPos", wt.BOOL, ct.POINTER(wt.POINT))
_foreground = _bind(_user, "SetForegroundWindow", wt.BOOL, wt.HWND)
_track = _bind(
    _user, "TrackPopupMenu", wt.UINT, wt.HMENU, wt.UINT, ct.c_int, ct.c_int, ct.c_int, wt.HWND, wt.LPVOID
)
_destroy_menu = _bind(_user, "DestroyMenu", wt.BOOL, wt.HMENU)


class Tray:
    def __init__(self, icon_path: Path, callback: Callable[[str], None]):
        self._path = str(icon_path)
        self._callback = callback
        self._status = ("Download Guardian", False)
        self.english = False
        self._alert = None
        self._ready = threading.Event()
        self._stop = threading.Event()
        self._thread = None
        self._hwnd = None
        self._data = _IconData()
        self._ok = False

    def start(self) -> bool:
        if self._thread and self._thread.is_alive():
            return self._ok
        self._stop.clear()
        self._ready.clear()
        self._thread = threading.Thread(target=self._run, name="SteamTray", daemon=True)
        self._thread.start()
        if not self._ready.wait(6):
            self.stop()
            return False
        return self._ok

    def update(self, text: str, paused: bool = False):
        # Shell limits the tip to 127 UTF-16 code units, including surrogate pairs.
        tip = text.split("\0", 1)[0].encode("utf-16-le", "replace")[:254].decode("utf-16-le", "ignore")
        self._status = tip, paused
        if self._hwnd:
            _post(self._hwnd, _UPDATE, 0, 0)

    def alert(self, title, body, warning=False):
        def trim(text, limit):
            return (
                text.split("\0", 1)[0]
                .encode("utf-16-le", "replace")[: limit * 2]
                .decode("utf-16-le", "ignore")
            )

        self._alert = trim(title, 63), trim(body, 255), warning
        if self._hwnd and self._ok:
            _post(self._hwnd, _ALERT, 0, 0)

    def stop(self):
        self._stop.set()
        hwnd = self._hwnd
        if hwnd:
            _post(hwnd, _CANCELMODE, 0, 0)
            _post(hwnd, _CLOSE, 0, 0)
        if self._thread and self._thread is not threading.current_thread():
            self._thread.join(3)

    def _popup(self, hwnd):
        menu = _menu()
        if not menu:
            return
        try:
            _append(menu, 0, 1, "Open" if self.english else "显示面板")
            _append(menu, 0, 2, "Check now" if self.english else "立即检查")
            _append(
                menu,
                0,
                3,
                ("Resume" if self._status[1] else "Pause")
                if self.english
                else ("继续监测" if self._status[1] else "暂停监测"),
            )
            _append(menu, 0x800, 0, None)
            _append(menu, 0, 4, "Exit" if self.english else "退出")
            point = wt.POINT()
            if not _cursor(ct.byref(point)):
                return
            _foreground(hwnd)
            cmd = _track(menu, 0x182, point.x, point.y, 0, hwnd, None)
            _post(hwnd, 0, 0, 0)
            if 1 <= cmd <= 4:
                self._callback(("show", "check", "pause", "quit")[cmd - 1])
        finally:
            _destroy_menu(menu)

    def _handle(self, hwnd, msg, wparam, lparam):
        try:
            if msg == _CLOSE:
                self._stop.set()
                return 0
            if msg == _ALERT and self._alert and self._ok:
                title, body, warning = self._alert
                self._alert = None
                self._data.title, self._data.info = title, body
                self._data.info_flags = (2 if warning else 1) | 0x80
                self._data.flags = 0x10
                _notify(_MODIFY, ct.byref(self._data))
                self._data.flags = 7
                return 0
            if msg == _ICON:
                if lparam in (0x202, 0x405):  # WM_LBUTTONUP
                    self._callback("show")
                elif lparam == 0x205:  # WM_RBUTTONUP
                    self._popup(hwnd)
                return 0
            if msg in (_UPDATE, _TIMER, _taskbar) and msg and self._ok:
                self._data.tip = self._status[0]
                data = ct.byref(self._data)
                if _notify(_MODIFY, data) or _notify(_ADD, data):
                    _kill_timer(hwnd, 1)
                else:
                    _set_timer(hwnd, 1, 3000, None)
                return 0
        except Exception:
            logging.exception("托盘消息处理失败")
            return 0
        return _default(hwnd, msg, wparam, lparam)

    def _run(self):
        name = "SteamDownloadGuardTray_" + str(id(self))
        wc = _WindowClass(proc=_wndproc(self._handle), instance=_module(None), name=name)
        atom = icon = None
        try:
            atom = _register(ct.byref(wc))
            if not atom:
                raise ct.WinError(ct.get_last_error())
            # A hidden top-level window receives Explorer's TaskbarCreated broadcast.
            self._hwnd = _create(0, name, "", 0x80000000, 0, 0, 0, 0, None, None, wc.instance, None)
            if not self._hwnd:
                raise ct.WinError(ct.get_last_error())
            size = _user.GetSystemMetrics(49) or 16
            icon = _load(None, self._path, 1, size, size, 0x10)
            self._data = _IconData(
                ct.sizeof(_IconData),
                self._hwnd,
                1,
                7,
                _ICON,
                icon or _stock(None, 32512),
                self._status[0],
            )
            if not self._data.icon or not _notify(_ADD, ct.byref(self._data)):
                return
            self._ok = True
            self._ready.set()
            msg = wt.MSG()
            while not self._stop.is_set() and _get(ct.byref(msg), None, 0, 0) > 0:
                _dispatch(ct.byref(msg))
        except Exception:
            logging.exception("托盘启动失败")
        finally:
            if self._ok:
                _notify(_DELETE, ct.byref(self._data))
            self._ok = False
            if self._hwnd:
                _destroy(self._hwnd)
                self._hwnd = None
            if icon:
                _free(icon)
            if atom:
                _unregister(name, wc.instance)
            self._ready.set()
