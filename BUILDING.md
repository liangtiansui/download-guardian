**简体中文**　·　[English](./BUILDING.en.md)　·　[项目介绍](./README.md)

# 发布与验证

正式包使用 `release.py` 构建。使用 Windows x64、官方 CPython 3.12.10 x64（含 Tcl/Tk）、PowerShell 7 和可用的 Microsoft Defender。日常运行不需要自建签名密钥。构建会读取本机的 Windows 用户签名密钥，并使用现有 Defender 云防护和样本提交设置，不改变策略。

## 验证下载

保留一份独立可信的 `Verify-Download.cmd`。它包含对应版本的公钥、ZIP 摘要及其签名，双击后选择一个或多个 ZIP。它只读取文件，不解压、不运行所选内容。绿色 `[OK]` 才表示签名与内容一致。命令行执行 `.\Verify-Download.cmd --verify` 可检查同目录下同名的官方包。没有匹配文件也会返回失败。

如要独立核对验包工具本身，请从原先可信的记录中取得它的 SHA-256，比较下列命令的结果。不要信任来源不明的工具或其附带的校验文件。

```powershell
Get-FileHash -Algorithm SHA256 -LiteralPath .\Verify-Download.cmd
```

解压至空目录。使用受保护的 `Start.cmd` 启动或执行 `.\Start.cmd --verify` 仅校验。验证时先由系统 PowerShell 验证签名，再核对解压目录中的文件内容、缺失文件、额外文件和重解析点。两个版本的登录自启也经过此入口。直接执行包内解释器、主程序或脚本不会经过这道检查。

## 构建步骤

检查源文件、运行时基线和公钥指纹后，可运行以下本地测试。普通用户无需构建签名包。

```powershell
python -B -m unittest discover
.\powershell\Test-Engine.ps1
.\powershell\Test-Language.ps1
.\tools\scan_release.ps1 -SelfTest
```

以下步骤仅供持有项目发布密钥的维护者使用。首次构建前请运行全部基础检查，完成后再测试实际签名包。

```powershell
python -B -u release.py
python -B -m unittest discover
```

正式输出在 `dist\v<版本号>\`。构建前没有签名包时，依赖实际发布包的测试会跳过，打包后需再次执行并确认没有跳过。程序拒绝覆盖已有版本。测试副本会模拟被替换的 DLL、伪造清单、隐藏文件、错误签名、不同版本的清单混用和 ZIP 追加内容，不使用真实恶意代码。发布前复核两份 ZIP、`Verify-Download.cmd`、`RELEASE.sha256`、`RELEASE.sha256.sig` 及两份 ZIP 校验文件，上传后再核对 GitHub 的每份资产摘要。

- `build_portable.py` 核对完整的 Python/Tcl/Tk 运行时基线和所有原生文件的发布者。升级 Python 时需独立验证官方分发源、版本与文件差异，再审查更新基线。
- `tools/scan_release.ps1` 对每个解压目录、ZIP 和验包工具进行不自动处置的按需扫描。报告不完整、扫描失败、检测到威胁或内容变化均停止发布。被动模式按需扫描不能替代实时保护。
- `build_windows.py`、单独调用 `build_portable.py` 和 `package_scripts.py` 只用于开发调试，其独立输出不包含完整的签名流程，禁止作为正式包分发。

## 签名与密钥

清单是 UTF-8 无 BOM、LF 换行的字节序列。首行绑定项目、版本及 APP、LITE 或 RELEASE 范围。签名采用 ECDSA P-256 和 SHA-256，格式为 64 字节 IEEE P1363。每个 ZIP 内的 `FILES.sha256` 与 `FILES.sha256.sig` 保护启动器和其余载荷。独立 `RELEASE.sha256` 与 `RELEASE.sha256.sig` 保护两个完整 ZIP。独立验包工具将这两份数据直接嵌入，不依赖下载目录中可替换的相邻校验文件。

`tools/publisher.pub` 只含 Base64 编码的 Windows ECC 公钥。首次建立项目时由 `tools/sign.ps1 -Initialize` 建立当前用户的不可导出 Windows CNG 签名密钥。已有公钥时，找不到私钥会停止构建，不会自动替换密钥。私钥不放进仓库、脚本、压缩包或发布资产。请保护签发电脑及当前 Windows 账号。同一用户下的恶意程序仍可能调用该密钥签名。更换电脑、重装系统或怀疑密钥已泄露时，需要通过独立渠道重新发布并确认新公钥指纹。

这是项目自行签发的分发签名，不会向系统导入根证书，也不提供商业 Authenticode 发布者认证。验签可以识别签发后的改动，不能判断签发时的程序本身是否安全。

项目公钥的 SHA-256 指纹为 `FFC38D7D2DA002466E895FAC210FE829D0D6ABCED2A0C402D5DB1F3A3CE86110`，计算对象是对 `tools/publisher.pub` 解码后的原始字节。
