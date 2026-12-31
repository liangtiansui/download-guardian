"""Short, localized status text. Diagnostic logs keep the original parser language."""

import math
import re

STATES = {
    "准备监测": ("Starting", "Reading Steam's local download status."),
    "等待 Steam": ("Waiting for Steam", "Open Steam and sign in to start monitoring."),
    "等待下载": ("Ready", "Start a download in Steam. Scheduled and paused updates are left alone."),
    "正在下载": ("Downloading", "Steam is downloading. Progress is based on the last saved manifest."),
    "Steam 正在处理": ("Processing", "Steam is installing, verifying, writing data or changing tasks."),
    "正在切换下载": ("Switching tasks", "Waiting for Steam to start the next item."),
    "等待重试": ("Retry pending", "Waiting for Steam's delay or the next retry window."),
    "可以重试": ("Ready to retry", "Read-only check. No resume command was sent."),
    "等待确认": ("Check download", "Review the interruption in Steam. Automatic retry is off."),
    "等待文件释放": (
        "File busy",
        "Waiting for the file to become available. Check the log for open handles.",
    ),
    "游戏运行中": ("In game", "Resume attempts are deferred while a game is running."),
    "下载已暂停": ("Paused in Steam", "Your pause is respected. Resume from the Steam client."),
    "本轮跳过": ("Rechecking", "Steam or your settings changed. Checking again next cycle."),
    "重试已暂停": ("Retry limit", "No progress after repeated requests. Review the download in Steam."),
    "已请求续传": ("Retry requested", "Waiting for Steam to confirm progress."),
    "需要查看 Steam": (
        "Action needed",
        "Check free space, permissions, file locks and connectivity in Steam.",
    ),
    "检查失败": ("Check failed", "Steam data is temporarily unavailable. The next check will retry."),
}


ACTIVITY = {
    "启动": "Started",
    "暂停监测": "Monitoring paused",
    "继续监测": "Monitoring resumed",
    "已退出助手": "Monitor closed",
    "启动失败": "Startup failed",
    "面板错误": "Dashboard error",
    "下载已完成": "Download complete",
    "Steam 已确认完成": "Steam confirmed completion",
    "Steam 已恢复任务": "Steam resumed the task",
    "Steam 已恢复任务，下载量已增加": "Steam resumed the task · progress increased",
    "已解除防休眠，恢复系统原有睡眠策略": "Restored normal sleep settings",
    "下载完成，进入 60 秒电源操作倒计时": "Queue complete · 60-second countdown started",
    "已取消本次电源操作，任务或客户端状态发生变化": "Power action cancelled · Steam status changed",
    "检查超时或窗口已收起，取消本次电源操作": "Power action cancelled · check timed out or window hidden",
    "队列完成，执行本次选择的电源操作 sleep": "Queue complete · requesting sleep",
    "队列完成，执行本次选择的电源操作 shutdown": "Queue complete · requesting shutdown",
}
RETRY_REASONS = {
    "文件被占用": "File busy",
    "网络连接中断": "Connection lost",
    "连接超时": "Connection timed out",
    "下载源不可用": "Download source unavailable",
    "下载服务器无法连接": "Download server unavailable",
    "下载超时": "Download timed out",
}
LOCK_RESULTS = {
    "允许共享写入": "Shared writes allowed",
    "存在共享冲突": "Sharing conflict",
    "文件区域被锁定": "File region locked",
    "访问被拒绝": "Access denied",
}


def activity_text(text, english):
    """Translate known event formats without rewriting game names or the on-disk log."""
    if not english:
        return text
    if text.startswith("自动防休眠已生效 · Windows 线程状态 "):
        return "Sleep protection active · Windows " + text.rsplit(" ", 1)[-1]
    if text.startswith("更改防休眠状态失败，Windows 错误 "):
        return "Sleep protection failed · Windows error " + text.rsplit(" ", 1)[-1]
    if text.startswith("电源操作失败 "):
        return "Power action failed · " + text.split(" ", 1)[-1]
    if re.match(r"^App \d+ · (报错现场|续传前|占用复查) ", text):
        app, _, detail = text.partition(" · ")
        if detail.endswith("占用查询不可用"):
            return f"{app} · File lock lookup unavailable"
        segments = detail.split(" · ")
        if len(segments) >= 3:
            who = " · ".join(segments[1:-1])
            who = who.replace("未知进程", "Unknown process").replace("未捕获持有者", "No owner found")
            who = re.sub(r" 等 (\d+) 个进程$", r" (\1 processes)", who).replace("、", ", ")
            result = LOCK_RESULTS.get(segments[-1], segments[-1].replace("系统错误", "Windows error"))
            return f"{app} · {result} · {who}"
    game, sep, event = text.rpartition(" · ")
    if event in STATES:
        return game + sep + STATES[event][0]
    if event in ACTIVITY:
        return game + sep + ACTIVITY[event]
    retry = re.fullmatch(r"(.+)，已请求续传（([\d,]+) 字节，库 (\d+)）", event)
    if retry:
        reason = RETRY_REASONS.get(retry[1], retry[1])
        return f"{game}{sep}{reason} · retry requested · {retry[2]} bytes, library {retry[3]}"
    return text


def describe(report, english):
    if not english:
        return report.state, report.info, report.diagnosis
    state, body = STATES.get(report.state, ("Review Steam", "Open Steam to review this download."))
    text = (report.info or "") + (report.diagnosis or "")
    hint = ""
    for keywords, message in (
        (
            ("空间", "磁盘已满"),
            "Free up space on the target drive. Steam may also need room for unpacking.",
        ),
        (
            ("占用", "共享冲突", "释放"),
            "Close the app using the file when safe. See the log for process details.",
        ),
        (
            ("权限", "写入", "读取失败"),
            "Check drive health and library permissions. No files were changed.",
        ),
        (("网络", "超时", "下载源", "下载服务器"), "Check your connection and Steam download region."),
        (("损坏",), "Use Steam to verify installed files after backing up any mods."),
    ):
        if any(key in text for key in keywords):
            hint = message
            break
    return state, body, hint


def progress_text(game, english):
    if not game or game.total <= 0:
        return "—", "No saved progress" if english else "暂无已保存的进度", 0
    frac = min(1.0, max(0.0, game.done / game.total))
    pct = "100%" if frac == 1 else f"{math.floor(frac * 1000) / 10:.1f}%"
    size = f"{max(game.done, 0) / 2**30:.2f} / {game.total / 2**30:.2f} GiB"
    return pct, size, frac
