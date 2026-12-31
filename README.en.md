[简体中文](./README.md)　·　**English**

# Download Guardian

**A Windows companion for Steam downloads.** Start a download in Steam. Download Guardian checks progress every 30 seconds, alerts you to interruptions, and keeps your PC awake during downloads and verification. When the queue clears, Windows resumes its usual sleep schedule.

**[Download v0.1.2](https://github.com/liangtiansui/download-guardian/releases/tag/v0.1.2)**　·　[Verify and build](./BUILDING.en.md)　·　[Report an issue](https://github.com/liangtiansui/download-guardian/issues)

## Choose an edition

| Windows x64 | [Desktop app](https://github.com/liangtiansui/download-guardian/releases/download/v0.1.2/DownloadGuardian-App-win64.zip) | [PowerShell Lite](https://github.com/liangtiansui/download-guardian/releases/download/v0.1.2/DownloadGuardian-PowerShell.zip) |
| --- | --- | --- |
| Best for | Transfer speed, time estimates and detailed diagnostics | A quiet tray icon with status updates and alerts |
| Requirements | Python and Tk included | PowerShell 7 or Windows PowerShell 5.1 with local scripts permitted |
| Monitoring | Progress, completion, recovery and error alerts | Basic progress, completion, recovery and error alerts |
| Sleep protection | AC power by default, optional battery mode | AC power only |
| Experimental retry | Selected network failures and file locks | Selected network failures |
| When the queue finishes | Restore normal sleep settings, or choose sleep or shutdown for this queue | Restore normal sleep settings |

Both editions support English and Simplified Chinese, optional startup at sign-in, and tray operation. Neither requires a separate Python installation or a Download Guardian account. You still need to sign in to Steam on this PC.

## Get started

1. Download one ZIP from the table and the matching [Verify-Download.cmd](https://github.com/liangtiansui/download-guardian/releases/download/v0.1.2/Verify-Download.cmd). [Check the verifier itself](./BUILDING.en.md) against a trusted record, then double-click it and select the ZIP.
2. After you see a green `[OK]`, **extract the entire archive into a new, empty folder**. Keep the verifier outside that folder. Double-click `Start.cmd` in the extracted folder. It checks the signature and files before launching.
3. Start a download in Steam. Closing the desktop window leaves the app in the tray. In Lite, double-click the tray icon to check progress or right-click for settings. To switch editions, turn off startup at sign-in and quit the current edition first. Only one can run at a time.

**Change language**　Click **English** or **中文** at the top of the desktop window. In Lite, right-click the tray icon and select the other language. Each edition remembers your choice. The links at the top of this guide switch between English and Simplified Chinese.

> If you see `[STOP]`, verification fails, or Windows blocks execution, stop. Look for extra files or download a fresh copy and extract it into an empty folder. Keep device security settings in place and use the verified launcher.

## When a download stalls

- **Check what Steam is doing.** Network traffic can drop to zero during unpacking, disk writes or verification. The monitor checks the client, library manifests and download logs together. Saved progress can lag. Time estimates cover data transfer only.
- **Investigate file locks.** The desktop app checks for sharing conflicts and tries to identify processes with the file open. A short-lived lock may disappear before the check. An open handle alone does not establish the cause. The app never forces a process to quit.
- **Manual pauses and scheduled updates are respected.** Monitoring and alerts are on by default. Experimental retry sends a request to Steam only for eligible errors. Repeated failures without progress increase the delay and eventually stop retries. Requests and confirmed recoveries are counted separately. The monitor suppresses retries while the legacy Steam helper runs.

## Power and privacy

The display can turn off while the PC stays awake. Manual sleep, closing a laptop lid, a restart or a power loss can still interrupt a download. Save your work before selecting sleep or shutdown for a queue. The desktop app starts a **60-second cancellable countdown** only after observing activity, a confirmed completion and an empty queue. New work, uncertain status or a Steam restart cancels the action.

Download Guardian runs locally, requires no AI service and does not upload its logs. Settings and diagnostic records live in `%LOCALAPPDATA%\DownloadGuardian`. Check for game names, process names and timestamps before sharing logs. To uninstall, disable startup at sign-in, quit the monitor and remove the extracted folder.

This independent project is unaffiliated with Valve. [Section 4 of the Steam Subscriber Agreement](https://store.steampowered.com/subscriber_agreement/?l=english#4) restricts automated interactions. We recommend keeping the default monitoring mode and resuming downloads manually. Steam commands and log formats may change, and recovery is never guaranteed.

The desktop package includes the Windows runtime. See `runtime/LICENSE.txt` for Python and Microsoft runtime terms and `runtime/tcl/tk8.6/license.terms` for Tk. Follow the bundled terms when using or redistributing these components.

[简体中文](./README.md)　·　[Signing, verification and builds](./BUILDING.en.md)
