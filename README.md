**简体中文**　·　[English](./README.en.md)

# Download Guardian

**Windows 上的 Steam 下载助手。** 在 Steam 里开始下载，助手每 30 秒查看一次进度，下载和校验期间防止电脑因空闲而睡眠。任务结束后，Windows 恢复原有的睡眠设置。

Monitor Steam downloads on Windows, get alerts when they stall, and keep your PC awake while they run. [Read the English guide →](./README.en.md)

**[下载 v0.1.2](https://github.com/liangtiansui/download-guardian/releases/tag/v0.1.2)**　·　[校验与构建](./BUILDING.md)　·　[报告问题](https://github.com/liangtiansui/download-guardian/issues)

## 选一个版本

| Windows x64 | [App 面板版](https://github.com/liangtiansui/download-guardian/releases/download/v0.1.2/DownloadGuardian-App-win64.zip) | [PowerShell 轻量版](https://github.com/liangtiansui/download-guardian/releases/download/v0.1.2/DownloadGuardian-PowerShell.zip) |
| --- | --- | --- |
| 适合 | 想看速度、剩余时间和故障详情 | 只想在托盘看状态和收提醒 |
| 运行环境 | 已包含 Python 和 Tk | PowerShell 7 或允许执行脚本的 Windows PowerShell 5.1 |
| 监测与提醒 | 进度、完成、恢复和故障提醒 | 简要进度、完成、恢复和故障提醒 |
| 防空闲睡眠 | 默认接通电源时生效，可选电池模式 | 仅接通电源时生效 |
| 实验性续传 | 特定网络故障、文件占用 | 特定网络故障 |
| 下载完成后 | 恢复系统设置，也可为本次队列选择睡眠或关机 | 恢复系统设置 |

两个版本都支持中英文、登录自启和托盘运行，无需另装 Python 或注册账号。下载游戏仍需在本机登录 Steam。

## 第一次使用

1. 下载上表中的一个 ZIP 和同版本的 [Verify-Download.cmd](https://github.com/liangtiansui/download-guardian/releases/download/v0.1.2/Verify-Download.cmd)。先通过可信渠道[核对验包工具](./BUILDING.md)，再双击它，选择下载的 ZIP。
2. 看到绿色 `[OK]` 后，把 ZIP **完整解压到新的空文件夹**。将验包工具留在文件夹外。双击解压目录中的 `Start.cmd`，启动器会先检查签名和文件。
3. 在 Steam 开始下载。App 点击关闭后留在托盘，轻量版双击托盘图标查看状态，右键打开菜单。要换版本，先关闭原版本的登录自启并退出。两个版本不能同时运行。

**切换语言**　面板版点击窗口顶部的 **English** 或 **中文**。轻量版右键托盘图标，选择另一种语言。两个版本分别记住你的选择。此文档也可通过页首的 **English** 和 **简体中文** 来回切换。

> 如果看到 `[STOP]`、校验出错或系统不允许运行，请停止操作。检查是否混入了其他文件，必要时重新下载和解压。不要直接启动内部脚本绕过校验，也不要关闭系统安全策略。

## 下载卡住时

- **先看 Steam 在做什么。** 写盘、解压或校验时，网速可能暂时为零。助手会结合客户端状态、游戏库清单和下载日志判断。进度可能滞后，剩余时间只估算传输阶段。
- **查看文件占用。** 面板版会尝试识别打开目标文件的进程，并检查共享冲突。短暂占用可能查不到，打开文件的进程也未必是故障原因。助手不会强制结束进程。
- **手动暂停和计划更新会被保留。** 默认只监测和提醒。实验性续传仅在符合条件的故障下向 Steam 请求重试。持续没有进展时会延长间隔并停止尝试。发出请求和确认恢复分别计数。检测到旧版 Steam 下载助手时，新版不会重复请求。

## 电源与隐私

防休眠允许屏幕熄灭，无法阻止手动睡眠、合盖、断电或系统重启。面板版可选择在本次队列完成后睡眠或关机，请先保存工作。只有观察到下载运行、Steam 确认完成且整个队列为空时，才进入 **60 秒可取消倒计时**。状态不明、开始新任务或 Steam 重启时会取消操作。

程序在本机运行，不需要 AI 服务，不上传运行日志。设置和诊断记录位于 `%LOCALAPPDATA%\DownloadGuardian`，可能包含游戏名、进程名和时间，分享前请检查。关闭登录自启并退出后即可移除解压目录。

本项目独立开发，未经 Valve 授权或背书。[Steam 订户协议第 4 节](https://store.steampowered.com/subscriber_agreement/?l=schinese#4) 对自动化交互有限制。建议使用默认的监测和手动处理模式。客户端命令及日志格式可能改变，无法保证所有下载都能恢复。

面板版随附 Windows 运行时。Python 和 Microsoft 运行库的相关条款见 `runtime/LICENSE.txt`，Tk 条款见 `runtime/tcl/tk8.6/license.terms`。使用或再次分发这些组件时，请遵守随附条款。

[English](./README.en.md)　·　[签名、验证与构建](./BUILDING.md)
