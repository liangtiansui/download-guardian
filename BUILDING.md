# 构建与验证

在 Windows x64 使用带 Tcl/Tk 的 64 位 CPython 3.12 和可运行本地脚本的 PowerShell。发布构建不需要下载 Python 第三方包。首次构建建议先运行离线检查。

```powershell
python -B -m unittest discover
python -B steam_guard.pyw --self-test
.\powershell\Test-Engine.ps1
.\powershell\Guardian.ps1 -SelfTest
```

测试使用临时模拟 Steam 游戏库，不发出真实的下载、关机或睡眠指令。若系统不允许脚本，请遵守设备策略，在可用环境里验证轻量版。

## 发布两个版本

```powershell
python -B build_portable.py
python -B package_scripts.py --powershell-only
```

- `dist\DownloadGuardian-App-win64.zip` 包含应用源码、官方 CPython 运行时和 Tk 组件。构建时检查运行时签名与本机路径，再调用随包的 `pythonw.exe` 运行界面自检。运行时的签名不涵盖本项目代码。
- `dist\DownloadGuardian-PowerShell.zip` 仅收录托盘脚本、监测脚本、启动入口、图标和使用说明。可在支持的 PowerShell 中用 `.\powershell\Guardian.ps1 -Once` 进行本机只读检查。
- 两个文件各有同名的 `.sha256` 校验文件。解压后均使用 `Start.cmd` 启动。不要只复制其中的可执行文件。
- `build_windows.py` 保留了独立封装 EXE 的开发测试流程，由 `requirements-build.txt` 锁定打包依赖。这个未签名的实验产物不在正式发布清单内。

校验示例

```powershell
foreach ($name in 'DownloadGuardian-App-win64.zip', 'DownloadGuardian-PowerShell.zip') {
    $file = Join-Path '.\dist' $name
    $expected = (Get-Content -LiteralPath "$file.sha256" -Raw).Split(' ')[0]
    if ((Get-FileHash -LiteralPath $file -Algorithm SHA256).Hash -ne $expected) {
        throw "文件校验失败 $name"
    }
}
```

## 本机配置

App 版读取 `%LOCALAPPDATA%\DownloadGuardian\settings.json` 并写入轮换日志。轻量版读取同一目录下的 `lite.json`。两个版本分别使用当前用户的 `DownloadGuardian` 和 `DownloadGuardianLite` 登录启动项，均默认关闭。测试与发布不包含这些文件或启动项。
