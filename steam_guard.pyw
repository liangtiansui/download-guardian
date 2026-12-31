"""Download Guardian for Windows. The tray owns one instance per user session."""

import ctypes as ct
from ctypes import wintypes as wt
from dataclasses import replace
from pathlib import Path
import os
import queue
import sys
import subprocess
import threading
import time
import tkinter as tk
from tkinter import messagebox

import watcher
from display import activity_text, describe, progress_text
from file_locks import LockCapture
from guardian import (
    DATA,
    LOGFILE,
    NAME,
    VERSION,
    Finish,
    Notifications,
    Options,
    battery,
    duration,
    finish_action,
    power_allowed,
    set_startup,
    startup_command,
    startup_value,
)
from queue_session import Awake
from tray import Tray
from watcher import INTERVAL, Report, Watcher, logger

ICON = Path(__file__).resolve().with_name("guard.ico")
BASE = r"Local\DownloadGuardian_F7C6925B_"
K = ct.WinDLL("kernel32", use_last_error=True)
K.CreateEventW.restype = K.OpenEventW.restype = wt.HANDLE
K.CreateEventW.argtypes = [wt.LPVOID, wt.BOOL, wt.BOOL, wt.LPCWSTR]
K.OpenEventW.argtypes = [wt.DWORD, wt.BOOL, wt.LPCWSTR]
K.WaitForSingleObject.argtypes = [wt.HANDLE, wt.DWORD]
K.SetEvent.argtypes = K.CloseHandle.argtypes = [wt.HANDLE]
BG, CARD, NAVY = "#EFF3F8", "#FFFFFF", "#102439"
INK, DIM, MUTED = "#122C43", "#4B6479", "#657B90"
CYAN, GREEN, GOLD = "#65E9CD", "#007764", "#A6520B"
BLUE, RULE = "#155AD3", "#DEE6EF"


def legacy_running():
    event = K.OpenEventW(0x100000, False, r"Local\SteamDownloadGuard_97BAA6C3_Show")
    if event:
        K.CloseHandle(event)
    return bool(event)


class Panel:
    def __init__(self, root, signals, background=False, testing=False):
        self.root, self.signals, self.testing = root, signals, testing
        root.withdraw()
        root.title(NAME)
        root.configure(bg=BG)
        root.iconbitmap(str(ICON))
        root.resizable(False, False)
        self.scale = min(root.winfo_fpixels("1i") / 96, root.winfo_screenheight() / 730)
        self.opts = Options() if testing else Options.read()
        self.inbox = queue.SimpleQueue()
        self.enabled = threading.Event()
        self.retry = threading.Event()
        self.capture = LockCapture(self.enabled.is_set)
        self.watch = Watcher(self.capture)
        self.awake = Awake()
        self.finish = Finish()
        self.alerts = Notifications()
        self.busy = self.quitting = False
        self.legacy = False if testing else legacy_running()
        self.next_check = self.last_check = self.last_tick = 0
        self.epoch = 0
        self.level = None if testing else battery()
        self.report = Report("准备监测", "正在读取本机 Steam 的下载状态。")
        self.tray = Tray(ICON, self.inbox.put)
        self.visible_icon = not testing and self.tray.start()
        self.sync()
        self.build()
        root.protocol("WM_DELETE_WINDOW", self.hide)
        root.bind("<Escape>", lambda _: self.hide())
        self.refresh()
        root.update_idletasks()
        x = (root.winfo_screenwidth() - root.winfo_reqwidth()) // 2
        y = (root.winfo_screenheight() - root.winfo_reqheight()) // 2
        root.geometry(f"+{max(0, x)}+{max(0, y - 18)}")
        if not testing:
            if not background or not self.visible_icon:
                self.show()
            self.tick()

    def t(self, cn, en):
        return en if self.opts.english else cn

    def px(self, n):
        return max(1, round(n * self.scale)) if n else 0

    def font(self, size, bold=False):
        family = "Segoe UI" if self.opts.english else "Microsoft YaHei UI"
        return family, -self.px(size), "bold" if bold else "normal"

    def label(self, parent, text="", size=14, color=DIM, bold=False, **kw):
        return tk.Label(
            parent,
            text=text,
            anchor="w",
            bg=parent["bg"],
            fg=color,
            font=self.font(size, bold),
            bd=0,
            padx=0,
            pady=0,
            **kw,
        )

    def row(self, parent, x=0, y=0, bg=None):
        f = tk.Frame(parent, bg=bg or parent["bg"])
        f.pack(fill="x", padx=self.px(x), pady=self.px(y))
        return f

    def button(self, parent, text, fn, style="link"):
        bg, fg, active = {
            "link": (parent["bg"], BLUE, "#E2ECFB"),
            "head": ("#243D54", "#E6F0FF", "#335069"),
            "language": ("#174950", CYAN, "#235D60"),
            "primary": (BLUE, "white", "#1149AF"),
            "sub": ("#DFE8F5", INK, "#CFDDF0"),
            "cancel": ("#FFE8CD", "#844500", "#FBD69E"),
        }[style]
        return tk.Button(
            parent,
            text=text,
            command=fn,
            cursor="hand2",
            relief="flat",
            bd=0,
            highlightthickness=0,
            font=self.font(14, style == "primary"),
            bg=bg,
            fg=fg,
            activebackground=active,
            activeforeground=fg,
            padx=self.px(5 if style == "link" else 14),
            pady=self.px(7),
        )

    def build(self):
        for child in self.root.winfo_children():
            child.destroy()
        p, t = self.px, self.t
        header = self.row(self.root, bg=NAVY)
        tk.Frame(header, width=p(612), height=p(3), bg=CYAN).pack(fill="x")
        brand = self.row(header, 24, 18)
        icon = tk.Canvas(brand, bg=NAVY, width=p(34), height=p(36), highlightthickness=0)
        icon.pack(side="left", padx=(0, p(12)))
        icon.create_polygon(
            *[p(i) for i in (17, 1, 32, 6, 31, 22, 26, 29, 17, 35, 8, 29, 3, 22, 2, 6)], fill=CYAN
        )
        icon.create_line(*[p(i) for i in (17, 9, 17, 23, 10, 16, 17, 23, 24, 16)], fill=NAVY, width=p(3))
        self.label(brand, NAME, 21, "white", True).pack(side="left")
        self.button(brand, t("设置", "Settings"), self.settings, "head").pack(side="right")
        self.language = self.button(brand, t("English", "中文"), self.toggle_language, "language")
        self.language.config(padx=p(10), disabledforeground=MUTED)
        self.language.pack(side="right", padx=(p(4), p(8)))
        self.status = self.label(brand, "", 13, CYAN, True)
        self.status.pack(side="right", padx=p(10))
        box = self.row(self.root, 20, 15, CARD)
        a = self.row(box, 18, 14)
        self.game = self.label(a, "Steam", 20, INK, True)
        self.game.pack(side="left")
        self.state = self.label(a, "", 14, BLUE, True)
        self.state.pack(side="right")
        self.bar = tk.Canvas(box, highlightthickness=0, bg="#E8EEF5", height=p(7), width=p(490))
        self.bar.pack(fill="x", padx=p(18))
        self.bar.bind("<Configure>", lambda e: self.paint())
        metrics = self.row(box, 18, 11)
        self.metrics = []
        for i, title in enumerate(
            [
                t("传输进度", "Progress"),
                t("最近网速", "Recent rate"),
                t("估计剩余", "Time left"),
                t("恢复 / 请求", "Resumed / sent"),
            ]
        ):
            col = tk.Frame(metrics, bg=CARD)
            col.grid(row=0, column=i, sticky="ew")
            metrics.columnconfigure(i, weight=1, uniform="col")
            self.label(col, title, 12, MUTED).pack(anchor="w")
            num = self.label(col, "—", 17, INK, True)
            num.pack(anchor="w", pady=(p(2), 0))
            self.metrics.append(num)
        self.info = self.label(box, "", 14, DIM, justify="left", wraplength=p(525))
        self.info.pack(anchor="w", padx=p(18), pady=(0, p(12)))
        self.note = self.label(box, "", 13, GOLD, True, justify="left", wraplength=p(522))
        self.power = self.row(self.root, 20, 0, "#DDF3ED")
        self.power_text = self.label(self.power, "", 13, GREEN, True)
        self.power_text.pack(side="left", padx=p(14), pady=p(10))
        self.action_btn = self.button(self.power, "", self.end_menu)
        self.action_btn.pack(side="right", padx=p(9))
        toolbar = self.row(self.root, 20, 13)
        self.check = self.button(toolbar, t("立即检查", "Check now"), self.inspect, "primary")
        self.check.pack(side="left")
        self.toggle = self.button(toolbar, "", self.pause, "sub")
        self.toggle.pack(side="left", padx=p(9))
        self.button(toolbar, t("Steam 下载页", "Steam downloads"), self.open_downloads).pack(side="left")
        self.clock = self.label(toolbar, "", 12)
        self.clock.pack(side="right")
        board = self.row(self.root, 20, 0, CARD)
        strip = self.row(board, 18, 5)
        self.label(strip, t("最近动态", "Activity"), 15, INK, True).pack(side="left")
        self.button(strip, t("查看日志", "Local log"), self.open_log).pack(side="right")
        self.rows = []
        for _ in range(3):
            line = self.row(board, 18, 2)
            stamp = self.label(line, "", 12, MUTED)
            stamp.pack(side="left", padx=(0, p(15)))
            body = self.label(line, "", 13, INK)
            body.pack(side="left")
            self.rows.append((stamp, body))
        tk.Frame(board, bg=CARD, height=p(10)).pack()
        footer = self.row(self.root, 20, 9)
        self.footer = self.label(footer, "", 12, DIM)
        self.footer.pack(side="left")
        self.button(footer, t("退出", "Exit"), self.quit).pack(side="right")
        if self.visible_icon:
            self.button(footer, t("收起到托盘", "Hide to tray"), self.hide).pack(
                side="right", padx=p(10)
            )

    def dialog(self, title):
        top = tk.Toplevel(self.root, bg=CARD)
        top.title(title)
        top.transient(self.root)
        top.iconbitmap(str(ICON))
        top.resizable(False, False)
        top.geometry(
            f"+{max(0, self.root.winfo_x() + self.px(35))}+{max(0, self.root.winfo_y() + self.px(30))}"
        )
        top.bind("<Escape>", lambda _: top.destroy())
        top.grab_set()
        return top

    def apply_options(self, new, parent, startup=None):
        """Changing only the display language must not invalidate a live Steam check."""
        if not self.testing:
            changed_startup = False
            try:
                if startup is not None and startup != (startup_value() == startup_command()):
                    set_startup(startup)
                    changed_startup = True
                new.save()
            except OSError as exc:
                if changed_startup:
                    try:
                        set_startup(not startup)
                    except OSError as rollback:
                        messagebox.showerror(NAME, f"{exc}\n{rollback}", parent=parent)
                        return
                messagebox.showerror(NAME, str(exc), parent=parent)
                return
        monitoring_changed = replace(new, english=self.opts.english) != self.opts
        self.opts = new
        self.tray.english = new.english
        if monitoring_changed:
            self.sync()
            self.next_check = 0
        if parent is not self.root:
            parent.destroy()
        self.build()
        self.refresh()

    def toggle_language(self):
        if self.quitting or self.finish.deadline is not None or self.root.grab_current() is not None:
            return
        self.apply_options(replace(self.opts, english=not self.opts.english), self.root)

    def settings(self):
        if self.finish.deadline is not None:
            self.cancel_action()
        t, p = self.t, self.px
        win = self.dialog(t("设置", "Settings"))
        self.label(win, t("监测设置", "Preferences"), 20, INK, True).pack(
            anchor="w", padx=p(24), pady=p(14)
        )
        choices = {}

        def option(name, caption, current):
            var = tk.BooleanVar(win, value=current)
            choices[name] = var
            b = tk.Checkbutton(
                win,
                text=caption,
                variable=var,
                anchor="w",
                bg=CARD,
                activebackground=CARD,
                font=self.font(15),
                fg=INK,
                selectcolor=CARD,
                bd=0,
                cursor="hand2",
                highlightthickness=0,
                padx=0,
                pady=p(5),
            )
            b.pack(anchor="w", padx=p(24))
            return b

        option(
            "startup",
            t("登录 Windows 后在托盘运行", "Start in tray at Windows sign-in"),
            not self.testing and startup_value() == startup_command(),
        )
        option(
            "notify",
            t("完成、恢复和故障时发送系统通知", "Notify on completion, recovery and issues"),
            self.opts.notify,
        )
        option(
            "prevent_sleep",
            t("下载、校验和安装时防止空闲睡眠", "Keep Windows awake while downloading or installing"),
            self.opts.prevent_sleep,
        )
        option(
            "on_battery",
            t("使用电池时也防休眠（电量需高于 20%）", "Also on battery above 20%"),
            self.opts.on_battery,
        )
        option(
            "auto_resume",
            t("尝试自动续传（实验性）", "Try automatic resume (experimental)"),
            self.opts.auto_resume,
        )
        self.label(
            win,
            t(
                "仅在明确报错后向 Steam 请求重试。会调用客户端命令，可能受 Steam 协议及版本变化影响。旧助手运行时，新版不会重复请求。",
                "Sends a Steam client command after specific errors. Review Steam's terms before enabling. Disabled while the legacy helper runs.",
            ),
            13,
            GOLD,
            wraplength=p(428),
            justify="left",
        ).pack(anchor="w", padx=p(27), pady=p(3))
        option("english", "English interface / 使用英文界面", self.opts.english)
        self.label(
            win,
            t("日志与设置仅保存在本机。", "Settings and logs stay on this PC.") + f"   v{VERSION}",
            12,
            MUTED,
        ).pack(anchor="w", padx=p(25), pady=p(5))
        buttons = self.row(win, 22, 14)

        def apply():
            new = replace(self.opts, **{k: v.get() for k, v in choices.items() if k != "startup"})
            self.apply_options(new, win, choices["startup"].get())

        self.button(buttons, t("保存设置", "Save"), apply, "primary").pack(side="right")
        self.button(buttons, t("取消", "Cancel"), win.destroy).pack(side="right", padx=p(8))
        self.button(buttons, t("本机数据目录", "Local data"), lambda: os.startfile(str(DATA))).pack(
            side="left"
        )

    def cancel_action(self):
        self.finish.cancel()
        self.refresh()

    def end_menu(self):
        if self.finish.deadline is not None:
            self.cancel_action()
            return
        t, p = self.t, self.px
        win = self.dialog(t("本次下载完成后", "After this queue"))
        self.label(win, t("本次队列完成后", "When this queue finishes"), 18, INK, True).pack(
            anchor="w", padx=p(20), pady=p(14)
        )
        self.label(
            win,
            t(
                "仅对本次监测生效。需要先观察到下载并确认队列完成。睡眠或关机前会显示 60 秒倒计时，可随时取消。请先保存工作。",
                "One session only. Requires observed activity and confirmed completion. You can cancel during a 60-second countdown. Save your work first.",
            ),
            14,
            DIM,
            wraplength=p(414),
            justify="left",
        ).pack(anchor="w", padx=p(20))

        def choose(action):
            if action != "none" and not messagebox.askokcancel(
                NAME,
                t("确认下载完成后让电脑", "After this queue, allow Windows to ")
                + self.action_text(action)
                + t("？请先保存工作。", "? Save your work first."),
                parent=win,
            ):
                return
            self.epoch += 1
            self.finish.arm(action)
            self.next_check = 0
            win.destroy()
            self.refresh()

        actions = self.row(win, 20, 18)
        for action in ("none", "sleep", "shutdown"):
            b = self.button(
                actions,
                self.action_text(action),
                lambda a=action: choose(a),
                "primary" if action == self.finish.action else "sub",
            )
            if action != "none" and (self.opts.paused or self.testing):
                b.config(state="disabled")
            b.pack(side="left", padx=p(4))

    def action_text(self, action):
        return {
            "none": self.t("恢复系统设置", "Normal power"),
            "sleep": self.t("睡眠", "Sleep"),
            "shutdown": self.t("关机", "Shut down"),
        }[action]

    def open_downloads(self):
        if self.testing:
            return
        try:
            os.startfile("steam://open/downloads")
        except OSError:
            messagebox.showerror(
                NAME,
                self.t(
                    "无法打开 Steam，请检查客户端是否已安装。",
                    "Could not open Steam. Check that the client is installed.",
                ),
                parent=self.root,
            )

    def open_log(self):
        try:
            os.startfile(str(LOGFILE))
        except OSError:
            os.startfile(str(DATA))

    def sync(self):
        self.epoch += 1
        self.tray.english = self.opts.english
        if self.opts.paused:
            self.enabled.clear()
            self.finish.cancel()
        else:
            self.enabled.set()
        if self.opts.auto_resume and not self.legacy:
            self.retry.set()
        else:
            self.retry.clear()
        if not power_allowed(self.opts, self.level):
            self.awake.set(False)

    def clip(self, text, limit, label):
        if self.root.tk.call("font", "measure", label["font"], text) <= self.px(limit):
            return text
        a, b = 0, len(text)
        while b - a > 1:
            mid = (a + b) // 2
            if self.root.tk.call("font", "measure", label["font"], text[:mid] + "…") <= self.px(limit):
                a = mid
            else:
                b = mid
        return text[:a] + "…"

    def paint(self):
        self.bar.delete("all")
        _, _, pct = progress_text(self.report.game, self.opts.english)
        if pct:
            self.bar.create_rectangle(
                0, 0, self.bar.winfo_width() * pct, self.px(7), fill=BLUE, outline=""
            )

    def refresh(self):
        t, p, r = self.t, self.px, self.report
        paused = self.opts.paused
        status, info, note = describe(r, self.opts.english)
        if paused:
            status = t("已暂停", "Paused")
            info = t(
                "助手已暂停，Steam 本身的下载不受影响。",
                "Monitoring is paused. Steam continues independently.",
            )
            note = ""
        if self.awake.error:
            power = t("防休眠设置失败", "Power request failed")
        elif self.awake.on:
            power = t("下载期间保持唤醒，屏幕可熄灭", "Keeping PC awake · display may sleep")
        elif paused or not self.opts.prevent_sleep:
            power = t("使用系统休眠设置", "Normal sleep settings")
        elif self.level == -1:
            power = t("电源状态未知，使用系统设置", "Unknown power source · normal sleep")
        elif not power_allowed(self.opts, self.level):
            power = t("使用电池，已恢复系统休眠", "On battery · normal sleep settings")
        else:
            power = t("自动防休眠待命", "Sleep protection ready")
        color = GOLD if self.awake.error else GREEN
        self.status.config(
            text=t("●  暂停中", "●  Paused")
            if paused
            else t("●  每 30 秒监测", "●  Checking every 30s"),
            fg="#F9C588" if paused else CYAN,
        )
        name = r.game.name if r.game else t("Steam 下载", "Steam downloads")
        self.game.config(text=self.clip(name, 325, self.game))
        self.state.config(
            text=status,
            fg=GOLD
            if paused
            or r.diagnosis
            or r.state
            in {
                "下载已暂停",
                "等待重试",
                "等待文件释放",
                "等待确认",
                "需要查看 Steam",
                "重试已暂停",
                "检查失败",
            }
            else BLUE,
        )
        pct, vol, _ = progress_text(r.game, self.opts.english)
        speed = f"{r.speed_mbps / 8:.1f} MB/s" if r.speed_mbps is not None and not paused else "—"
        values = (pct, speed, duration(None if paused else r.eta_seconds), f"{r.confirmed} / {r.sent}")
        for label, text in zip(self.metrics, values):
            label.config(text=self.clip(text, 124, label))
        if r.game and r.game.total > 0 and not paused:
            info = vol + "   ·   " + info
        self.info.config(text=info[:185])
        if note:
            self.note.config(text=note[:155])
            self.note.pack(anchor="w", padx=p(18), pady=(0, p(11)))
        else:
            self.note.pack_forget()
        self.paint()
        self.toggle.config(text=t("继续监测", "Resume") if paused else t("暂停监测", "Pause"))
        self.check.config(state="disabled" if paused or self.busy else "normal")
        stamp = time.strftime("%H:%M:%S", time.localtime(self.last_check)) if self.last_check else "—"
        self.clock.config(text=t("上次检查   ", "Checked   ") + stamp)
        self.power_text.config(text=power, fg=color)
        self.language.config(state="normal" if self.finish.deadline is None else "disabled")
        if self.finish.deadline is None:
            self.action_btn.config(
                text=t("完成后 · ", "After · ") + self.action_text(self.finish.action),
                bg=self.power["bg"],
                fg=GREEN,
            )
        else:
            self.countdown()
        retry = (
            t("自动续传已开", "Retry on") if self.retry.is_set() else t("仅监测与提醒", "Monitor only")
        )
        if self.legacy:
            retry = t("旧助手正在运行，本窗口不重复续传", "Legacy helper active · retries delegated")
        self.footer.config(text=retry + "    ·    v" + VERSION)
        self.tray.update(f"{NAME} · {status}\n{name}   {pct}\n{power}", paused)
        self.activity()

    def activity(self):
        if self.testing:
            return
        try:
            with LOGFILE.open("rb") as f:
                f.seek(max(0, f.seek(0, 2) - 8000))
                lines = [
                    s
                    for s in f.read().decode("utf-8", "ignore").splitlines()
                    if s[:4].isdigit() and len(s) > 21
                ]
            for labels, line in zip(self.rows, reversed(lines[-3:])):
                stamp, body = labels
                stamp.config(text=line[11:19])
                text = activity_text(line[21:], self.opts.english)
                body.config(text=self.clip(text, 441, body))
        except OSError:
            pass

    def show(self):
        self.root.deiconify()
        self.root.lift()

    def hide(self):
        if self.finish.deadline is not None:
            self.cancel_action()
        if self.visible_icon:
            self.root.withdraw()
        else:
            self.root.iconify()

    def pause(self):
        new = replace(self.opts, paused=not self.opts.paused)
        try:
            new.save()
        except OSError as exc:
            messagebox.showerror(NAME, str(exc), parent=self.root)
            return
        self.opts = new
        self.sync()
        if new.paused:
            self.capture.current = None
        logger.info("暂停监测" if new.paused else "继续监测")
        self.next_check = 0
        self.refresh()

    def inspect(self):
        if self.testing or self.busy or not self.enabled.is_set() or self.quitting:
            return
        legacy = legacy_running()
        if legacy != self.legacy:
            self.legacy = legacy
            self.sync()
        self.busy = True
        self.check.config(state="disabled")
        self.next_check = time.monotonic() + INTERVAL
        epoch = self.epoch
        read_only = self.finish.deadline is not None
        attempt = self.retry.is_set() and not read_only

        def still_enabled():
            # Monitoring and completion events remain active when retries are off.
            return (
                self.enabled.is_set()
                and epoch == self.epoch
                and (not attempt or (self.retry.is_set() and not legacy_running()))
            )

        def worker():
            started = time.monotonic()
            try:
                result = self.watch.check(live=not read_only, enabled=still_enabled, auto_resume=attempt)
            except Exception as exc:
                logger.exception("检查失败")
                result = Report(
                    "检查失败",
                    f"读取 Steam 时发生 {type(exc).__name__}，将自动重试。",
                    sent=self.watch.total,
                    confirmed=self.watch.confirmed,
                    keep_awake=None,
                )
            self.inbox.put((epoch, result, time.monotonic(), read_only, started))

        threading.Thread(target=worker, name="SteamCheck", daemon=True).start()

    def countdown(self):
        left = max(0, int(self.finish.deadline - time.monotonic() + 0.99))
        caption = self.action_text(self.finish.action)
        self.power_text.config(
            text=self.t(f"将在 {left} 秒后{caption}", f"{caption} in {left}s"), fg=GOLD
        )
        self.action_btn.config(text=self.t("取消操作", "Cancel"), bg="#FFE4BF", fg=GOLD)

    def alert(self, title, body, warning=False):
        if self.opts.notify:
            self.tray.alert(title, body, warning)

    def process(self, entry):
        epoch, r, checked, read_only, started = entry
        self.busy = False
        if not self.enabled.is_set() or epoch != self.epoch:
            self.refresh()
            return
        self.last_check = time.time()
        self.report = r
        self.level = battery()
        allow = power_allowed(self.opts, self.level)
        self.awake.set(r.keep_awake if allow else False)
        t = self.t
        for event, name in self.alerts.consume(r, checked):
            if event == "completed":
                logger.info("%s · 下载已完成", name)
                self.alert(t("下载已完成", "Download complete"), name)
            elif event == "recovered":
                self.alert(
                    t("Steam 已恢复任务", "Steam resumed a task"),
                    t("本次已恢复 ", "Resumed this session · ") + name,
                )
            else:
                state, info, hint = describe(r, self.opts.english)
                self.alert(name + " · " + state, hint or info, True)
        # Observations predating the deadline cannot authorize a power action.
        deadline = self.finish.deadline
        check_time = started if deadline is not None else time.monotonic()
        outcome = self.finish.check(r, self.watch.client, check_time)
        if outcome == "countdown":
            self.show()
            self.root.lift()
            self.tray.alert(
                NAME,
                t("队列已完成，60 秒内可以取消电源操作。", "Queue complete. Cancel within 60 seconds."),
                True,
            )
            logger.info("下载完成，进入 60 秒电源操作倒计时")
        elif outcome == "cancelled":
            logger.info("已取消本次电源操作，任务或客户端状态发生变化")
        elif outcome in ("sleep", "shutdown"):
            # Require a brand-new read-only observation, on-time UI delivery and no active modal.
            if (
                read_only
                and time.monotonic() - started < 3
                and self.root.grab_current() is None
                and self.root.state() == "normal"
                and not self.testing
            ):
                try:
                    logger.info("队列完成，执行本次选择的电源操作 %s", outcome)
                    finish_action(outcome)
                except (OSError, RuntimeError, subprocess.SubprocessError) as exc:
                    logger.warning("电源操作失败 %s", type(exc).__name__)
                    self.alert(NAME, t("Windows 未完成电源操作。", "Power action failed."), True)
            else:
                logger.info("检查超时或窗口已收起，取消本次电源操作")
        self.refresh()

    def tick(self):
        for handle, action in self.signals:
            if K.WaitForSingleObject(handle, 0) == 0:
                self.inbox.put(action)
        while not self.inbox.empty():
            item = self.inbox.get()
            if isinstance(item, tuple):
                self.process(item)
            elif item == "quit":
                self.quit()
                return
            else:
                {"show": self.show, "check": self.inspect, "pause": self.pause}[item]()
        now = time.monotonic()
        if self.awake.expire():
            self.refresh()
        if now - self.last_tick >= 1:
            self.last_tick = now
            if self.finish.deadline is not None:
                self.countdown()
                if now >= self.finish.deadline:
                    self.inspect()
            if self.awake.on and not power_allowed(self.opts, battery()):
                self.level = battery()
                self.awake.set(False)
                self.refresh()
        if now >= self.next_check:
            self.inspect()
        self.root.after(300, self.tick)

    def quit(self):
        self.quitting = True
        self.enabled.clear()
        self.finish.cancel()
        self.awake.set(False)
        self.capture.close()
        self.tray.stop()
        if not self.testing:
            logger.info("已退出助手")
        self.root.destroy()


def self_test():
    """Offline packaging smoke test. No registry writes, live Steam or power actions."""
    from watcher import Game

    root = tk.Tk()
    panel = Panel(root, [], testing=True)
    panel.visible_icon = True
    game = Game(1, "Sample", 0, Path("."), 0, 0, 5 * 2**30, 10 * 2**30, 0)
    try:
        for english in [True, False]:
            panel.language.invoke()
            if panel.opts.english != english or panel.tray.english != english:
                raise RuntimeError("Language switch failed")
            panel.report = Report("正在下载", "上次保存的进度。", game, speed_mbps=80)
            panel.refresh()
            root.update_idletasks()
            if panel.metrics[0]["text"] != "50.0%" or panel.metrics[1]["text"] != "10.0 MB/s":
                raise RuntimeError("Display self-test failed")
            panel.report = Report("等待确认", "网络连接中断", game, diagnosis="请检查网络。")
            panel.refresh()
            root.update_idletasks()
            if root.winfo_reqheight() > root.winfo_screenheight():
                raise RuntimeError("Panel exceeds screen")
    finally:
        panel.quit()


def main():
    ct.windll.user32.SetProcessDPIAware()
    if "--self-test" in sys.argv:
        self_test()
        return
    show = K.CreateEventW(None, False, False, BASE + "Show")
    opened = ct.get_last_error() == 183
    stop = K.CreateEventW(None, False, False, BASE + "Quit")
    if not show or not stop:
        raise ct.WinError(ct.get_last_error())
    try:
        if "--quit" in sys.argv:
            K.SetEvent(stop)
            return
        background = "--background" in sys.argv
        if opened:
            if not background:
                K.SetEvent(show)
            return
        DATA.mkdir(parents=True, exist_ok=True)
        watcher.LOGFILE = LOGFILE
        watcher.setup_log()
        logger.info("Download Guardian v%s · 启动", VERSION)
        root = tk.Tk()
        Panel(root, [(show, "show"), (stop, "quit")], background)
        root.report_callback_exception = lambda *args: logger.error("面板错误", exc_info=args)
        root.mainloop()
    finally:
        K.CloseHandle(show)
        K.CloseHandle(stop)


if __name__ == "__main__":
    try:
        main()
    except Exception:
        if "--self-test" in sys.argv:
            raise
        logger.exception("启动失败")
        ct.windll.user32.MessageBoxW(None, f"启动失败，请查看 {LOGFILE}", NAME, 16)
        sys.exit(1)
