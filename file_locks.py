"""Read-only, per-app Windows lock diagnostics for recent local Steam errors."""

import ctypes as c
from ctypes import wintypes as w
from dataclasses import dataclass
from datetime import datetime
import logging
import os
from pathlib import Path
import re
import stat
import threading
import time

FAILURE = re.compile(
    rb"^\[([\d: -]{19})\] AppID (\d{1,10}) update canceled : [^\r\n]*"
    rb'\(File locked\)\s+"([^"\r\n]+)"\s*$',
    re.I,
)
logger = logging.getLogger("steam_watcher")
k = c.WinDLL("kernel32", use_last_error=True)
n = c.WinDLL("ntdll")
INVALID = c.c_void_p(-1).value
k.CreateFileW.restype = w.HANDLE
k.CreateFileW.argtypes = [w.LPCWSTR, w.DWORD, w.DWORD, w.LPVOID, w.DWORD, w.DWORD, w.HANDLE]
k.CloseHandle.argtypes = [w.HANDLE]
k.GetDriveTypeW.argtypes = [w.LPCWSTR]
k.GetDriveTypeW.restype = w.UINT
n.NtQueryInformationFile.restype = w.LONG
n.NtQueryInformationFile.argtypes = [w.HANDLE, w.LPVOID, w.LPVOID, w.ULONG, c.c_int]
k.CreateToolhelp32Snapshot.restype = w.HANDLE
k.CreateToolhelp32Snapshot.argtypes = [w.DWORD, w.DWORD]
k.Process32FirstW.argtypes = k.Process32NextW.argtypes = [w.HANDLE, w.LPVOID]


class _Owners(c.Structure):
    _fields_ = [("count", w.ULONG), ("pids", c.c_size_t * 256)]


class _Process(c.Structure):
    _fields_ = [
        ("size", w.DWORD),
        ("usage", w.DWORD),
        ("pid", w.DWORD),
        ("heap", c.c_size_t),
        ("module", w.DWORD),
        ("threads", w.DWORD),
        ("parent", w.DWORD),
        ("priority", w.LONG),
        ("flags", w.DWORD),
        ("exe", w.WCHAR * 260),
    ]


def processes(ids):
    """Query only executable names for the observed PIDs, including protected services."""
    result = {pid: "未知进程" for pid in ids}
    if not ids:
        return result
    snapshot = k.CreateToolhelp32Snapshot(2, 0)
    if snapshot == INVALID:
        return result
    try:
        p = _Process()
        p.size = c.sizeof(p)
        ok = k.Process32FirstW(snapshot, c.byref(p))
        while ok:
            if p.pid in result:
                result[p.pid] = p.exe
            ok = k.Process32NextW(snapshot, c.byref(p))
    finally:
        k.CloseHandle(snapshot)
    return result


def _open(path, access):
    # SHARE_READ | SHARE_WRITE | SHARE_DELETE, OPEN_EXISTING, OPEN_REPARSE_POINT.
    # No creation, truncation, data reads, writes or forced handle closures.
    handle = k.CreateFileW(str(path), access, 7, None, 3, 0x00200000, None)
    if handle == INVALID:
        raise c.WinError(c.get_last_error())
    return handle


def owners(path):
    handle = _open(path, 0x80)  # FILE_READ_ATTRIBUTES
    try:
        ios = (c.c_size_t * 2)()
        out = _Owners()
        status = n.NtQueryInformationFile(handle, c.byref(ios), c.byref(out), c.sizeof(out), 47)
        if status < 0:
            raise OSError(f"NTSTATUS 0x{status & 0xFFFFFFFF:08X}")
        return set(out.pids[: out.count]) - {os.getpid()}
    finally:
        k.CloseHandle(handle)


def sharing_status(path):
    # Only after Steam has reported a lock. Test whether a writer could open
    # the existing file in fully shared mode and immediately close it, no I/O.
    try:
        handle = _open(path, 2)  # FILE_WRITE_DATA
    except OSError as exc:
        return getattr(exc, "winerror", None) or -1
    k.CloseHandle(handle)
    return 0


def failure(line, app):
    match = FAILURE.match(line)
    if match and int(match[2]) == app and 0 < app < 2**32:
        try:
            at = datetime.fromisoformat(match[1].decode()).timestamp()
            path = Path(match[3].decode("utf-8"))
            if path.is_absolute():
                return at, path
        except (ValueError, UnicodeError, OSError):
            pass
    return None


def local_drive(path):
    """Do not follow UNC paths, devices, network mappings or drive-relative paths."""
    return (
        path.is_absolute()
        and bool(re.fullmatch("[a-zA-Z]:", path.drive))
        and k.GetDriveTypeW(path.anchor) in (2, 3, 6)
    )  # removable, fixed, RAM disk


def verified(game, path):
    """Treat every path from a log as untrusted. Only probe an existing regular file."""
    folder = game.folder
    if (
        not local_drive(path)
        or not local_drive(folder)
        or folder.name.lower() != "steamapps"
        or not 0 < game.app < 2**32
    ):
        return False
    roots = [folder / "downloading" / str(game.app)]
    name = game.installdir
    if name and name == Path(name).name and name not in (".", ".."):
        roots.append(folder / "common" / name)
    if not any(path.parent.is_relative_to(base) for base in roots):
        return False
    # Walk from the drive downwards. A junction must be rejected before the
    # next stat call, including for the library's own ancestors.
    current = Path(path.anchor)
    for part in path.parts[1:]:
        if (
            part.endswith((" ", "."))
            or Path(part).is_reserved()
            or re.search(r'[:*?"<>|\x00-\x1f]', part)
        ):
            return False
        current /= part
        facts = current.lstat()
        if facts.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT:
            return False
    return stat.S_ISREG(facts.st_mode) and facts.st_nlink == 1 and path.resolve(strict=True) == path


@dataclass(frozen=True)
class Evidence:
    blocked: bool
    summary: str

    def __bool__(self):
        return self.blocked


def inspect_lock(game, path, stage):
    """A PID alone isn't proof. Correlate the lock report with a sharing test."""
    try:
        if not verified(game, path):
            return None
        captured = datetime.now().strftime("%H:%M:%S.%f")[:-3]
        try:
            ids = owners(path)
        except OSError:
            ids = set()
        error = sharing_status(path)
        names = processes(ids)
        who = "、".join(f"{names[pid]} (PID {pid})" for pid in sorted(names)[:4])
        if len(names) > 4:
            who += f" 等 {len(names)} 个进程"
        who = who or "未捕获持有者"
        result = {0: "允许共享写入", 32: "存在共享冲突", 33: "文件区域被锁定", 5: "访问被拒绝"}.get(
            error, f"系统错误 {error}"
        )
        # Never write game paths, log excerpts or filenames to the app log.
        logger.info("App %d · %s %s · %s · %s", game.app, stage, captured, who, result)
        return Evidence(error in (32, 33), f"{result}。当时打开文件的进程：{who}。")
    except (OSError, ValueError, RuntimeError):
        logger.info("App %d · %s 占用查询不可用", game.app, stage)
        return None


@dataclass(frozen=True)
class Source:
    log: Path
    folder: Path
    pid: int
    app: int
    installdir: str


class LockCapture:
    """Tail only this game's fresh errors, separately from the 30-second retry loop."""

    def __init__(self, enabled):
        self.enabled = enabled
        self.current = None
        self.stop = threading.Event()
        self.thread = None

    def select(self, client, game, position):
        if not client or not game or not game.partial:
            self.current = None
            return
        source = Source(
            client.exe.parent / "logs/content_log.txt",
            game.folder,
            client.pid,
            game.app,
            game.installdir,
        )
        if not self.current or self.current[0] != source:
            self.current = (source, position)
        if self.thread is None or not self.thread.is_alive():
            self.thread = threading.Thread(target=self._run, name="SteamLockCapture", daemon=True)
            self.thread.start()

    def _run(self):
        selected = None
        position = 0
        while not self.stop.wait(0.45):
            target = self.current
            if not target or not self.enabled():
                selected = None
                continue
            source, start = target
            if selected is not target:
                position = start
                selected = target
            try:
                with source.log.open("rb") as f:
                    size = f.seek(0, 2)
                    if size == position:
                        continue
                    if size < position:
                        position = 0
                    f.seek(max(position, size - 131072))
                    blob = f.read(131072)
                    end = blob.rfind(b"\n") + 1
                    position = f.tell() - len(blob) + end
                for line in blob[:end].splitlines():
                    hit = failure(line, source.app)
                    if (
                        hit
                        and -1 <= time.time() - hit[0] <= 4
                        and self.enabled()
                        and self.current is target
                    ):
                        inspect_lock(source, hit[1], "报错现场")
            except OSError:
                self.stop.wait(3)

    def close(self):
        self.stop.set()
        if self.thread:
            self.thread.join(1)
