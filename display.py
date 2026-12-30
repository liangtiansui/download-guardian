"""Short, localized status text. Diagnostic logs keep the original parser language."""

import math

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
            ("权限", "写入", "读取失败"),
            "Check drive health and library permissions. No files were changed.",
        ),
        (
            ("占用", "共享冲突", "释放"),
            "Close the app using the file when safe. See the log for process details.",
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
