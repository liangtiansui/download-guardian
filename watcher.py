"""Steam downloads on Windows. Steam owns its queue and all game files."""

from __future__ import annotations

import ctypes as c
from ctypes import wintypes as w
from dataclasses import dataclass, field
from datetime import datetime
import logging
import math
from logging.handlers import RotatingFileHandler
from pathlib import Path
import re
import subprocess
import time
import winreg
import file_locks


HOME = Path(__file__).resolve().parent
INTERVAL = 30
NO_PROGRESS_LIMIT = 5
LOGFILE = HOME / "运行记录.log"
logger = logging.getLogger("steam_watcher")
STEAM_KEY = r"Software\Valve\Steam"
REASONS = {
    "file locked": "文件被占用",
    "no connection": "网络连接中断",
    "connection timeout": "连接超时",
    "content unavailable": "下载源不可用",
    "content servers unreachable": "下载服务器无法连接",
    "network connection lost": "网络连接中断",
    "download timeout": "下载超时",
    "timeout": "连接超时",
}
PAUSED = {"suspended", "canceled", "cancelled", "paused", "user canceled"}
LABELS = {
    "disk write failure": "磁盘写入失败",
    "disk read failure": "磁盘读取失败",
    "not enough disk space": "磁盘空间不足",
    "missing file privileges": "缺少文件权限",
    "corrupt disk": "磁盘错误",
    "corrupt update files": "更新文件损坏",
}
ADVICE = {
    "file locked": "先退出相关游戏或编辑器，等文件释放。进程打开过文件不代表它一定阻止写入。",
    "not enough disk space": "请为该 Steam 库腾出空间，并预留解压和更新所需的空间。",
    "missing file privileges": "请在 Steam 的设置中打开存储空间，检查库文件夹权限或修复库。",
    "disk write failure": "请检查游戏库所在磁盘的可用空间、写入权限和磁盘健康状态。",
    "disk read failure": "请检查游戏库磁盘连接和健康状态，磁盘正常后再验证游戏文件。",
    "corrupt disk": "请先备份重要文件并检查磁盘健康状态，暂时不要反复写入。",
    "corrupt update files": "请在 Steam 中验证游戏文件的完整性，必要时检查下载缓存。",
    "content unavailable": "请在 Steam 下载设置中检查下载地区，稍后再试。",
    "content servers unreachable": "请检查网络和 Steam 下载地区，等待服务器可用。",
}


def advice(reason):
    if reason in ADVICE:
        return ADVICE[reason]
    if reason in REASONS:
        return "请检查网络连接及 Steam 是否在线，网络稳定后再尝试续传。"
    return "请打开 Steam 下载页面查看具体错误，助手不会强制续传。"


# Update running, uninstalling and active disk/transfer phases.
BUSY_MASK = (
    0x100 | 0x800 | 0x10000 | 0x20000 | 0x40000 | 0x80000 | 0x100000 | 0x200000 | 0x400000 | 0x800000
)


def setup_log():
    if not logger.handlers:
        log = RotatingFileHandler(LOGFILE, maxBytes=500_000, backupCount=2, encoding="utf-8")
        log.setFormatter(logging.Formatter("%(asctime)s  %(message)s", "%Y-%m-%d %H:%M:%S"))
        logger.addHandler(log)
        logger.setLevel(logging.INFO)


def reg(name, subkey="", default=0):
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, STEAM_KEY + subkey) as key:
            return winreg.QueryValueEx(key, name)[0]
    except OSError:
        return default


@dataclass(frozen=True)
class Client:
    exe: Path
    pid: int
    started: int
    gaming: bool = False


def steam():
    """Match the logged-in Steam process, even when its window is hidden."""
    pid = reg("pid", r"\ActiveProcess")
    if not pid or not reg("ActiveUser", r"\ActiveProcess"):
        return None
    kernel = c.WinDLL("kernel32", use_last_error=True)
    kernel.OpenProcess.restype = w.HANDLE
    handle = w.HANDLE(kernel.OpenProcess(0x1000, False, pid))
    if not handle:
        return None
    try:
        buf = c.create_unicode_buffer(32768)
        n = w.DWORD(len(buf))
        if not kernel.QueryFullProcessImageNameW(handle, 0, buf, c.byref(n)):
            return None
        exe = Path(buf.value)
        times = (c.c_ulonglong * 4)()
        if not kernel.GetProcessTimes(handle, *(c.byref(times, i * 8) for i in range(4))):
            return None
        if exe.name.lower() != "steam.exe" or exe != Path(reg("SteamExe", default="")):
            return None
        return Client(exe, pid, times[0] // 10_000_000 - 11644473600, bool(reg("RunningAppID")))
    finally:
        kernel.CloseHandle(handle)


LIBRARY = re.compile(r'(?m)^\s*"(\d+)"\s*\{\s*"path"\s*"([^"]+)"')
PAIR = re.compile(r'^\s*"(\w+)"\s*"((?:\\.|[^"\\])*)"\s*$')


@dataclass(frozen=True)
class Game:
    app: int
    name: str
    volume: int
    folder: Path
    flags: int
    result: int
    done: int
    total: int
    scheduled: int
    installdir: str = ""

    @property
    def partial(self):
        return (self.flags & 0x402) == 0x402 and 0 <= self.done < self.total


def manifest(path, volume):
    # Only the outer AppState keys count. DLC blocks repeat these keys.
    with path.open("r", encoding="utf-8-sig", errors="replace") as f:
        data = f.read(1_048_577)
    if (
        len(data) > 1_048_576
        or not data.rstrip().endswith("}")
        or "\ufffd" in data
        or len(re.findall(r"(?m)^\s*\{\s*$", data)) != len(re.findall(r"(?m)^\s*}\s*$", data))
    ):
        raise ValueError("游戏清单未写完")
    fields = {}
    for line in data.splitlines():
        if line.strip() == "}" or (line.strip() == "{" and fields):
            break
        if pair := PAIR.fullmatch(line):
            fields[pair[1].lower()] = pair[2]
    app = int(fields["appid"])
    if path.name.lower() != f"appmanifest_{app}.acf" or not 0 < app < 2**32:
        raise ValueError("清单编号不匹配")
    return Game(
        app,
        fields.get("name") or str(app),
        volume,
        path.parent,
        int(fields["stateflags"]),
        int(fields.get("updateresult", -1)),
        int(fields.get("bytesdownloaded", 0)),
        int(fields.get("bytestodownload", 0)),
        int(fields.get("scheduledautoupdate", 0)),
        fields.get("installdir", ""),
    )


class Snapshot(dict):
    """Record omissions so that skipped manifests cannot authorize a power action."""

    complete = True


def games(root):
    data = (root / "steamapps/libraryfolders.vdf").read_text("utf-8-sig", errors="replace")
    libraries = LIBRARY.findall(data)
    if not libraries:
        raise ValueError("无法识别 Steam 库列表")
    found, duplicate = Snapshot(), set()
    found.complete = (
        data.rstrip().endswith("}")
        and data.count("{") == data.count("}")
        and len(libraries) == len(re.findall(r'(?mi)^\s*"path"\s+', data))
    )
    for number, raw in libraries:
        folder = Path(raw.replace("\\\\", "\\")) / "steamapps"
        if not file_locks.local_drive(folder) or not folder.is_dir():
            found.complete = False
            continue
        for path in folder.iterdir():
            if not path.match("appmanifest_*.acf"):
                continue
            try:
                game = manifest(path, int(number))
            except (OSError, ValueError, KeyError):
                found.complete = False
                continue  # Steam may be replacing a manifest this instant.
            if game.app in found:
                duplicate.add(game.app)
            found[game.app] = game
    for app in duplicate:
        del found[app]
        found.complete = False
    return found


LINE = re.compile(rb"^\[([0-9 :\-]{19})\] (?:AppID (\d+) (.*)|Current download rate: ([0-9.]+) Mbps)")
RESULT = re.compile(r"scheduler finished : (.*?) \(result ([^,]+), state 0x[\da-f]+\)", re.I)


@dataclass
class Event:
    at: float
    kind: str
    reason: str = ""
    delay: int = 0


class History:
    """Incrementally follow content_log. Do not save raw lines, URLs or user data."""

    def __init__(self):
        self.latest = {}
        self.delays = {}
        self.rate = (0, 0)
        self.position = 0
        self.anchor = b""
        self.session = None
        self.lock_failures = {}
        self.successes = {}
        self.stream = object()
        self.priority_wait = set()

    def feed(self, line, started):
        m = LINE.match(line)
        if not m:
            return
        try:
            at = datetime.fromisoformat(m[1].decode()).timestamp()
        except ValueError:
            return
        if at < started - 2:
            return
        if m[4]:
            try:
                self.rate = at, float(m[4])
            except ValueError:
                pass
            return
        if not 1 <= len(m[2]) <= 10:
            return
        app = int(m[2])
        msg = m[3].decode("utf-8", "replace").strip().lower()
        if msg.startswith(("update canceled :", "update started :", "scheduler update :")):
            self.priority_wait.discard(app)
            if msg.startswith("update canceled : priority (suspended)"):
                self.priority_wait.add(app)
        if msg.startswith(("update started :", "update canceled :")):
            self.lock_failures.pop(app, None)
            self.successes.pop(app, None)
            if hit := file_locks.failure(line, app):
                self.lock_failures[app] = hit
        if result := RESULT.match(msg):
            mode, why = result.groups()
            delay = self.delays.pop(app, 0)
            self.successes.pop(app, None)
            if why == "no error":
                kind = "done"
                if mode == "removed from schedule":
                    self.successes[app] = at
            elif why in PAUSED:
                kind = "paused"
            elif mode == "removed from schedule" and why in REASONS:
                kind = "failed"
            else:
                kind = "blocked"
            self.latest[app] = Event(at, kind, why, delay)
        elif msg.startswith(
            (
                "app update changed :",
                "workshop update changed :",
                "update started :",
                "state changed :",
                "scheduler update :",
                "update canceled :",
                "scheduler finished :",
            )
        ):
            if delay := re.search(r"update delayed for (\d+) secs", msg):
                self.delays[app] = int(delay[1])
            if msg.startswith("update canceled :") or "stopping," in msg:
                kind = "stopping"
            elif msg.rstrip(", ") == "state changed : uninstalled":
                kind = "uninstalled"
            elif "update paused" in msg or "(suspended)" in msg:
                kind = "paused"
            elif (
                "running update" in msg or "update running" in msg or msg.startswith("update started :")
            ):
                self.delays.pop(app, None)
                kind = "receiving" if "downloading," in msg else "working"
            elif "fully installed" in msg and not any(
                flag in msg
                for flag in (
                    "update required",
                    "update queued",
                    "update started",
                    "update delayed",
                    "update scheduled",
                )
            ):
                kind = "done"
            else:
                kind = "waiting"
            if kind != "done":
                self.successes.pop(app, None)
            self.latest[app] = Event(at, kind)

    def read(self, client):
        key = client.pid, client.started
        path = client.exe.parent / "logs/content_log.txt"
        with path.open("rb") as f:
            size = f.seek(0, 2)
            f.seek(max(0, self.position - len(self.anchor)))
            if self.session != key or size < self.position or f.read(len(self.anchor)) != self.anchor:
                self.__init__()
                self.session = key
            f.seek(self.position)
            for line in f:
                if not line.endswith(b"\n"):
                    break
                self.feed(line, client.started)
                self.position += len(line)
            f.seek(max(0, self.position - 64))
            self.anchor = f.read(min(64, self.position))


@dataclass
class Report:
    state: str
    info: str
    game: Game | None = None
    sent: int = 0
    events: list[str] = field(default_factory=list)
    keep_awake: bool | None = False  # None means the inspection itself failed.
    diagnosis: str = ""
    speed_mbps: float | None = None
    progress: float | None = None
    eta_seconds: int | None = None
    confirmed: int = 0
    completed: tuple[str, ...] = ()
    queue_clear: bool = False
    idle_verified: bool = False

    def __post_init__(self):
        game = self.game
        if game and 0 <= game.done <= game.total < 2**64 and game.total > 0:
            self.progress = game.done / game.total
            # Steam rates are decimal megabits per second. Exclude disk/install time.
            if self.speed_mbps and 0.001 <= self.speed_mbps < 10**7 and game.done < game.total:
                self.eta_seconds = math.ceil(
                    (game.total - game.done) * 8 / (self.speed_mbps * 1_000_000)
                )


@dataclass
class Retry:
    sent_at: float
    done: int
    failures: int
    confirmed: bool = False


def allowed(game, event, now):
    if not game.partial or not event or event.kind != "failed" or event.reason not in REASONS:
        return False
    if game.scheduled > now or game.flags & BUSY_MASK:
        return False
    # A locked file leaves a specific paused + failed state. A network outage
    # also occurs with only the queued bit while Steam's retry delay runs.
    if event.reason == "file locked":
        return bool(game.flags & 0x200) and game.result == 39
    # During Steam's explicit "Update delayed" phase the queue bit may be
    # removed before the scheduled retry. A user pause must always win.
    return bool(
        (game.flags & 8 or event.delay or game.result > 0)
        and not game.flags & 0x200
        and game.result not in (4, 39)
    )


def updating(game):
    return bool(reg("Updating", rf"\Apps\{game.app}"))


def queue_idle(client, games_by_id, history, now):
    """Fail closed if a library or the final Steam status is unavailable."""
    if (
        not games_by_id
        or not getattr(games_by_id, "complete", False)
        or client.gaming
        or steam() != client
        or history.position == 0
    ):
        return False
    latest = history.latest
    if not latest:
        return False
    for app, event in latest.items():
        # Only ignore an old, confirmed uninstall absent from every library.
        # Never interpret it as a successful download or a completion event.
        if event.kind == "uninstalled" and app not in games_by_id and now - event.at >= 120:
            continue
        if event.kind != "done" or event.at > now + 2:
            return False
    for game in games_by_id.values():
        if (
            game.flags != 4
            or game.scheduled > now
            or game.done != game.total
            or game.result not in (0, 1)
            or min(game.done, game.total, game.scheduled) < 0
            or updating(game)
        ):
            return False
    return (client.exe.parent / "logs/content_log.txt").stat().st_size == history.position


def is_active(game, event, now):
    if not event or event.kind not in {"receiving", "working", "stopping"}:
        return False
    # A final log line can go missing on rotation. Do not keep a completed,
    # idle app awake forever on the strength of an old transfer record.
    if now - event.at > 120 and game.flags == 4 and not updating(game):
        return False
    return True


def resume(client, game):
    # Only send numbers read from the matching local manifest and library.
    subprocess.Popen(
        [str(client.exe), "-silent", "+app_install", str(game.app), str(game.volume)],
        cwd=client.exe.parent,
        creationflags=subprocess.CREATE_NO_WINDOW,
        close_fds=True,
    )


class Watcher:
    def __init__(self, capture=None):
        self.client = None
        self.snapshot = {}
        self.history = History()
        self.capture = capture
        self.retries = {}
        self.total = 0
        self.confirmed = 0
        self.last_state = None
        self.session = None
        self.last_work = None
        self.observed = {}
        self.stream = None

    def check(self, live=True, enabled=lambda: True, *, auto_resume=False):
        now = time.time()
        notes = []
        completed = []

        def report(state, info, game=None, *, keep_awake=False, diagnosis="", speed=None):
            if live and self.capture:
                self.capture.select(client, game, self.history.position)
            key = (state, game.app if game else None)
            if key != self.last_state:
                notes.append(f"{game.name} · {state}" if game else state)
                self.last_state = key
            if live:
                for note in notes:
                    logger.info(note)
            idle = bool(
                client
                and not keep_awake
                and not self.retries
                and not self.observed
                and queue_idle(client, self.snapshot, self.history, now)
            )
            return Report(
                state,
                info,
                game,
                self.total,
                notes,
                keep_awake,
                diagnosis=diagnosis,
                speed_mbps=speed,
                confirmed=self.confirmed,
                completed=tuple(completed),
                queue_clear=bool(completed) and idle,
                idle_verified=idle,
            )

        client = steam()
        self.client = client
        self.snapshot = {}
        if not client:
            self.last_work = None
            self.observed.clear()
            self.session = None
            return report("等待 Steam", "打开并登录 Steam 后自动检测下载。")
        session = client.pid, client.started
        if session != self.session:
            self.session = session
            self.retries.clear()
            self.observed.clear()
            self.last_work = None
        self.history.read(client)
        if self.stream is not self.history.stream:
            self.observed.clear()
            self.stream = self.history.stream
        all_games = games(client.exe.parent)
        self.snapshot = all_games
        latest = self.history.latest
        # Notifications require a download seen running on an earlier live
        # poll followed by Steam's explicit successful scheduler result.
        for app, (folder, observed_at) in list(self.observed.items()):
            g, e = all_games.get(app), latest.get(app)
            if not g or g.folder != folder or now - observed_at > 120 or now < observed_at:
                self.observed.pop(app)
            elif e and e.kind in {"paused", "blocked", "failed"}:
                self.observed.pop(app)
            elif e and e.kind == "done" and g.flags == 4 and not updating(g):
                self.observed.pop(app)
                final = self.history.successes.get(app, 0)
                if live and int(observed_at) <= final <= now + 2 and enabled():
                    completed.append(g.name)
                    notes.append(f"{g.name} · Steam 已确认完成")
        for app, attempt in list(self.retries.items()):
            g, e = all_games.get(app), latest.get(app)
            if not g or not e:
                continue
            if e.kind in {"done", "paused", "blocked"}:
                self.retries.pop(app)
            elif not attempt.confirmed and (
                g.done > attempt.done
                or (e.kind in {"working", "receiving"} and e.at >= int(attempt.sent_at))
            ):
                attempt.confirmed = True
                self.confirmed += 1
                notes.append(
                    f"{g.name} · Steam 已恢复任务" + ("，下载量已增加" if g.done > attempt.done else "")
                )

        active = [(g, latest[g.app]) for g in all_games.values() if is_active(g, latest.get(g.app), now)]
        if active:
            self.last_work = now
            if live and enabled():
                for current, ev in active:
                    if ev.kind in {"working", "receiving"}:
                        self.observed[current.app] = current.folder, now
            game, event = max(active, key=lambda row: row[1].at)
            at, speed = self.history.rate
            if event.kind == "receiving":
                recent = (
                    len(active) == 1
                    and at >= event.at
                    and -2 <= now - at < 100
                    and math.isfinite(speed)
                    and 0 <= speed < 10**7
                )
                detail = (
                    f"Steam 最近记录的速度为 {speed:.1f} Mbps"
                    if recent
                    else "等待 Steam 刷新下载速度和进度。"
                )
                return report("正在下载", detail, game, keep_awake=True, speed=speed if recent else None)
            return report(
                "Steam 正在处理", "正在准备、写盘、校验或切换任务，暂不干预。", game, keep_awake=True
            )
        busy = next((g for g in all_games.values() if g.flags & BUSY_MASK), None)
        if not busy:
            # Steam often persists only UpdateStarted, even while downloading.
            # The live registry flag covers a log rollover or a mid-download launch.
            busy = next(
                (
                    g
                    for g in all_games.values()
                    if g.partial
                    and not g.flags & 0x200
                    and g.scheduled <= now
                    and g.result == 0
                    and (g.app not in latest or latest[g.app].kind == "waiting")
                    and updating(g)
                ),
                None,
            )
        if busy:
            self.last_work = now
            if live and enabled() and busy.partial and not busy.flags & 0x800:
                self.observed[busy.app] = busy.folder, now
            return report(
                "Steam 正在处理", "Steam 的安装任务仍在运行，暂不干预。", busy, keep_awake=True
            )

        issues = sorted(
            (
                (g, latest[g.app])
                for g in all_games.values()
                if g.app in latest
                and (g.partial or (latest[g.app].kind == "blocked" and g.flags & 0x2))
                and latest[g.app].kind in {"paused", "failed", "blocked"}
            ),
            key=lambda pair: pair[1].at,
            reverse=True,
        )
        waiting = None
        exhausted = None
        for g, e in issues:
            if not allowed(g, e, now):
                continue
            last = self.retries.get(g.app)
            if not -2 <= now - e.at <= (3600 if not last else 6 * 3600):
                continue
            progressed = last and g.done > last.done + 1024 * 1024
            count = last.failures if last and not progressed else 0
            if count >= NO_PROGRESS_LIMIT:
                if exhausted is None:
                    exhausted = g, e
                continue
            delay = max(e.delay, 0 if e.reason == "file locked" else 30)
            due = e.at + delay
            if last:
                due = max(due, last.sent_at + min(600, 30 * 2 ** min(5, max(0, count - 1))))
            reason = REASONS[e.reason]
            if client.gaming:
                return report(
                    "游戏运行中", f"{reason}，退出游戏后再检查。", g, diagnosis=advice(e.reason)
                )
            hit = self.history.lock_failures.get(g.app)
            evidence = None
            if (
                live
                and e.reason == "file locked"
                and hit
                and 0 <= e.at - hit[0] <= 15
                and now - e.at < 120
                and (now >= due or not auto_resume)
                and enabled()
            ):
                evidence = file_locks.inspect_lock(g, hit[1], "续传前" if auto_resume else "占用复查")
            detail = getattr(evidence, "summary", "") + advice(e.reason)
            if not auto_resume:
                return report("等待确认", f"{reason}，请在 Steam 下载页手动继续。", g, diagnosis=detail)
            if now < due:
                if waiting is None:
                    waiting = (g, reason, due, detail)
                continue
            if not live:
                return report("可以重试", f"{reason}，只读检查。", g, keep_awake=True, diagnosis=detail)
            # Steam may keep its own handle until a request restarts the task.
            # Bound this extra wait, then fall back to normal retry/backoff.
            if evidence:
                return report(
                    "等待文件释放", "仍有共享冲突，下一轮再检查。", g, keep_awake=True, diagnosis=detail
                )
            # Recheck after reading the manifests, immediately before dispatch.
            self.history.read(client)
            current = games(client.exe.parent)
            if (
                steam() != client
                or self.history.latest.get(g.app) != e
                or current.get(g.app) != g
                or any(x.flags & BUSY_MASK for x in current.values())
                or any(updating(x) for x in current.values() if x.app != g.app)
                or any(is_active(x, self.history.latest.get(x.app), now) for x in current.values())
                or not enabled()
            ):
                return report("本轮跳过", "Steam 状态或监测设置已变化，下轮重新确认。", g)
            resume(client, g)
            self.retries[g.app] = Retry(now, g.done, count + 1)
            self.total += 1
            notes.append(f"{g.name} · {reason}，已请求续传（{g.done:,} 字节，库 {g.volume}）")
            return report(
                "已请求续传",
                f"{reason}，等待 Steam 确认是否恢复。",
                g,
                keep_awake=True,
                diagnosis=detail,
            )
        if waiting:
            g, why, due, detail = waiting
            return report(
                "等待重试",
                f"{why}，{time.strftime('%H:%M:%S', time.localtime(due))} 后再试。",
                g,
                keep_awake=True,
                diagnosis=detail,
            )
        if exhausted:
            g, e = exhausted
            return report(
                "重试已暂停",
                f"已尝试 {NO_PROGRESS_LIMIT} 次，下载未明显推进。请在 Steam 中检查。",
                g,
                diagnosis=advice(e.reason),
            )
        # Preserve power briefly between queue items only when Steam actually
        # suspended one for priority. Never turn an ordinary pause into a retry.
        if self.last_work is not None and 0 <= now - self.last_work < 90:
            pending = next(
                (
                    g
                    for g, e in issues
                    if e.kind == "paused"
                    and e.reason == "suspended"
                    and g.app in self.history.priority_wait
                    and not g.flags & 0x200
                    and g.scheduled <= now
                ),
                None,
            )
            if pending:
                return report("正在切换下载", "等待 Steam 开始下一项。", pending, keep_awake=True)
        if issues:
            g, e = issues[0]
            if e.kind == "paused":
                return report("下载已暂停", "保留 Steam 的暂停状态，等待你继续下载。", g)
            why = REASONS.get(e.reason) or LABELS.get(e.reason) or "未识别的错误"
            return report(
                "需要查看 Steam", f"{why}，未满足安全续传条件。", g, diagnosis=advice(e.reason)
            )
        return report("等待下载", "开始下载后自动监测，排队和计划更新保持原样。")


if __name__ == "__main__":
    print(Watcher().check(live=False))
